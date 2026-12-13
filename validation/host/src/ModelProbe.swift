// Linux-only controls. This executable never links to an Apple service.
// Keep the same SessionModel alive across changes to test its sticky flags.
#if os(Linux)
import AuditIO
import DeviceActivity
import FamilyControls
import Foundation
import ManagedSettings

@main
struct ModelProbe {
    @MainActor
    static func main() async throws {
        let args = CommandLine.arguments
        let model = SessionModel()
        let center = AuthorizationCenter.shared
        let operation = args[1]
        center.scenarioStatus = .approved
        let strict = args[2] == "strict"
        let revoke = args[3] == "revoke"
        let store = ManagedSettingsStore(named: .init("zen.sessions"))
        let windows = DeviceActivityCenter()
        if operation == "signals" {
            checkMessages()
            center.scenarioStatus = .notDetermined
            await model.requestAccess()
            precondition(model.authorizationError != nil && !model.requestingAccess)
            center.scenarioStatus = .approvedWithDataAccess
            model.authorizationChanged(.approvedWithDataAccess)
            precondition(model.authorizationError == nil && model.snapshot?.isReady == true)
            print("verified-signals")
            return
        }
        let before = try ZenEngine.snapshot()
        let rule = before.sessions.first
        if operation == "admit" {
            precondition(!revoke)
        } else {
            precondition(rule != nil && before.sessions.count == 1 && rule?.isStrict == strict)
        }
        if operation == "rapid" {
            // A denial observed in this process must survive a subsequent approval.
            // Do not wait for a new process to reconstruct the authorization state.
            model.authorizationChanged(.denied)
            center.scenarioStatus = .approvedWithDataAccess
            model.authorizationChanged(.approvedWithDataAccess)
            await requireRejected { try await model.start(seconds: 300, exceptions: ["Old"], strict: strict) }
            await model.read(foregroundEntry: false, revoked: false)
        } else {
            let kind = ProcessInfo.processInfo.environment["ZEN_REVIEW_DROP"]!
            let checkpoint = AuditIO.url(kind + "-warning.json")
            precondition(!FileManager.default.fileExists(atPath: checkpoint.path))
            let work = Task { @MainActor in
                if operation == "repair" {
                    await model.recover()
                    return Task.isCancelled
                }
                do {
                    try await model.start(seconds: 300, exceptions: ["Common", "New"], strict: strict)
                    return false
                } catch {
                    return error is CancellationError
                }
            }
            // A file is emitted by the registration double as it starts.
            // Do not cancel until actual production code has reached that step.
            for _ in 0..<1500 {
                if FileManager.default.fileExists(atPath: checkpoint.path) { break }
                try await Task.sleep(nanoseconds: 1_000_000)
            }
            precondition(model.busy && FileManager.default.fileExists(atPath: checkpoint.path))
            await requireRejected { try await model.eraseHistory() }
            await requireRejected { try await model.start(seconds: 60, exceptions: ["Common"]) }
            if revoke {
                center.scenarioStatus = .denied
                model.authorizationChanged(.denied)
                await model.read(foregroundEntry: true, revoked: true)
                center.scenarioStatus = .approved
                model.authorizationChanged(.approved)
            }
            work.cancel()
            let cancelled = await work.value
            precondition(cancelled && !model.busy && model.readError == nil)
            let after = try ZenEngine.snapshot()
            precondition(after.sessions.map(\.id) == before.sessions.map(\.id) && after.pending.isEmpty)
            precondition(after.sessions.first?.endTime == rule?.endTime)
            if operation == "admit" {
                precondition(windows.activities.count == before.sessions.count * 2)
                print("verified-admit-cancellation")
                return
            }
            precondition(operation == "repair" && windows.activities.count == 1)
            if !revoke {
                precondition(tryRetained(store, strict: strict))
                print("verified-repair-cancellation")
                return
            }
            await requireRejected { try await model.start(seconds: 300, exceptions: ["Common"]) }
            await model.read(foregroundEntry: false, revoked: false)
        }
        let denied = try ZenEngine.snapshot()
        precondition(windows.activities.isEmpty && denied.sessions.isEmpty && denied.pending.isEmpty)
        precondition(store.application.denyAppRemoval == nil && store.dateAndTime.requireAutomaticDateAndTime == nil)
        precondition(store.shield.applicationCategories == nil)
        precondition((denied.interrupted != nil) == strict)
        if strict {
            let prior = denied.interrupted!
            precondition(prior.allowedApplications.isEmpty && prior.endTime == rule?.endTime)
            await requireRejected { try await model.start(seconds: 300, exceptions: ["New"]) }
            await requireRejected { try await model.start(seconds: 300, exceptions: ["New"], strict: true, resuming: UUID()) }
            if operation == "rapid" {
                try await model.start(seconds: 7200, exceptions: ["New"], strict: true, resuming: prior.id)
                let resumed = model.snapshot!.sessions.first!
                precondition(resumed.isStrict && resumed.id != prior.id && resumed.endTime <= prior.endTime)
                precondition(resumed.allowedApplications == ["New"] && windows.activities.count == 2)
            }
        }
        print("verified-withdrawal")
    }

    private static func tryRetained(_ store: ManagedSettingsStore, strict: Bool) -> Bool {
        guard case .all(let exceptions)? = store.shield.applicationCategories else { return false }
        return exceptions == ["Old", "Common"] && store.application.denyAppRemoval == (strict ? true : nil)
            && store.dateAndTime.requireAutomaticDateAndTime == (strict ? true : nil)
    }

    @MainActor
    private static func requireRejected(_ action: @MainActor () async throws -> Void) async {
        do {
            try await action()
            preconditionFailure("Unexpected second operation")
        } catch {
            precondition(error is ZenError)
        }
    }

    private static func checkMessages() {
        for code in [EACCES, EPERM, ENOENT, EIO, ENOSPC] {
            let error = NSError(domain: NSPOSIXErrorDomain, code: Int(code))
            precondition(SessionPersistence.awaitingUnlock(error) == (code == EACCES || code == EPERM))
        }
        let standard = CocoaError(.fileReadNoPermission)
        precondition(SessionPersistence.awaitingUnlock(standard))
        precondition(!SessionPersistence.awaitingUnlock(CocoaError(.fileReadCorruptFile)))
        var log = ZenSnapshot()
        log.phase = .unlocked
        let finish = "EXPIRED id deadline_delta_seconds=5"
        let prefix = "RECOVERING monitor.end.zen.session.primary"
        let unknown = log.expirySummary
        for steps in [[prefix, finish, "ARMING id"], [prefix, finish, "COMMIT id"],
                      [prefix, finish, "INTERRUPTED id"], [prefix, finish, "FAILED_SAFE id"],
                      [prefix, finish, finish], [prefix, "EXPIRED id missing_timestamp"],
                      ["RECOVERING unknown", finish], [finish], [prefix]] {
            log.events.removeAll()
            steps.forEach { log.record($0) }
            precondition(log.expirySummary == unknown)
        }
        log.events.removeAll()
        log.record(prefix)
        log.record(finish)
        precondition(log.expirySummary != unknown)
        for _ in 0..<255 { log.record("no_source") }
        precondition(log.events.count == 256 && log.expirySummary == unknown)
    }
}
#else
#error("Linux tests only")
#endif
