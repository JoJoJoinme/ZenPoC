// Release-only control. Temporary simulator app with a synthetic local record.
// No Family Controls token, entitlement workaround or real wake registration.
#if targetEnvironment(simulator)
import FamilyControls
import Foundation
import ManagedSettings
import SwiftUI

@main
struct DeadlineProbe: App {
    var body: some Scene { WindowGroup { CleanupPanel() } }
}

private struct CleanupPanel: View {
    @State private var started = false
    var body: some View {
        Text("Disposable cleanup check").task {
            guard !started else { return }
            started = true
            do { try await measure() }
            catch { print("Release control stopped: " + error.localizedDescription) }
        }
    }

    private func settings() -> [String: Any] {
        let store = ManagedSettingsStore(named: .init("zen.sessions"))
        let category: String
        switch store.shield.applicationCategories {
        case nil: category = "unset"
        case .all(let permitted)?: category = permitted.isEmpty ? "all" : "unexpectedExceptions"
        default: category = "other"
        }
        let domains: String
        switch store.shield.webDomainCategories {
        case nil: domains = "unset"
        case .all(let permitted)?: domains = permitted.isEmpty ? "all" : "unexpectedExceptions"
        default: domains = "other"
        }
        let filter: String
        switch store.webContent.blockedByFilter {
        case nil: filter = "unset"
        case .all(let permitted)?: filter = permitted.isEmpty ? "all" : "unexpectedExceptions"
        default: filter = "other"
        }
        var state: [String: Any] = [
            "denyRemoval": store.application.denyAppRemoval.map { String($0) } ?? "unset",
            "automaticTime": store.dateAndTime.requireAutomaticDateAndTime.map { String($0) } ?? "unset",
            "category": category, "domains": domains, "filter": filter
        ]
        if #available(iOS 26.5, *) { state["active"] = store.isActive }
        return state
    }

    @MainActor private func measure() async throws {
        let env = ProcessInfo.processInfo.environment
        let trial = "__TRIAL__"
        let bundle = "dev.zenpoc.expiry.x" + trial
        guard trial.count == 10, trial.allSatisfy({ $0.isHexDigit }),
              Bundle.main.bundleIdentifier == bundle,
              env["SIMULATOR_DEVICE_NAME"] == "ZenExpiry-" + trial,
              let nonce = env["ZEN_DEADLINE_NONCE"], UUID(uuidString: nonce) != nil,
              let step = env["ZEN_DEADLINE_STEP"],
              ["warm", "seed", "inspect", "ended", "warning", "backup", "verify"].contains(step),
              AuthorizationCenter.shared.authorizationStatus == .notDetermined,
              Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String == "group." + bundle
        else { throw ZenError("Unapproved simulator fixture required") }
        let docs = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                               appropriateFor: nil, create: true)
        let target = docs.appendingPathComponent("expiry-" + nonce + ".json")
        // Control for simctl cold launch latency. The harness starts the
        // observer in advance. This does not request or imply an iOS wake.
        let processReadyAt = Date().timeIntervalSince1970
        if let raw = env["ZEN_INJECT_NOT_BEFORE"] {
            guard step == "backup", let targetTime = Double(raw), targetTime.isFinite,
                  targetTime - processReadyAt <= 350 else { throw ZenError("Invalid control time") }
            while targetTime > Date().timeIntervalSince1970 {
                let left = max(0, min(8, targetTime - Date().timeIntervalSince1970))
                try await Task.sleep(nanoseconds: UInt64(left * 1_000_000_000))
            }
        }
        let before = try ZenEngine.snapshot()
        var observed: [String: Any] = [
            "trial": trial, "step": step, "nonce": nonce, "bundle": bundle,
            "pid": ProcessInfo.processInfo.processIdentifier, "before": settings(), "processReadyAt": processReadyAt,
            "started": Date().timeIntervalSince1970, "phaseBefore": before.phase.rawValue,
            "sessionsBefore": before.sessions.count, "os": ProcessInfo.processInfo.operatingSystemVersionString,
            "authorization": String(describing: AuthorizationCenter.shared.authorizationStatus)
        ]
        switch step {
        case "seed":
            guard before.isReady && before.phase == .idle else { throw ZenError("Not an empty simulator") }
            // Synthetic Hard record, no authorization or wake registration.
            // Exercise the store and the already-expired cleanup branch only.
            let now = Date()
            let seed = ZenSession(id: UUID(), startTime: now, endTime: ZenPolicy.deadline(start: now, duration: 300),
                                  allowedApplications: [], strict: true, mode: .hard)
            var state = ZenSnapshot()
            state.sessions = [seed]
            state.updatePhase()
            state.record("Synthetic expiry control")
            try SessionPersistence.withLock { try SessionPersistence.save(state, to: $0) }
            let store = ManagedSettingsStore(named: .init("zen.sessions"))
            store.application.denyAppRemoval = true
            store.dateAndTime.requireAutomaticDateAndTime = true
            store.shield.applicationCategories = .all(except: [])
            store.shield.webDomainCategories = .all(except: [])
            store.webContent.blockedByFilter = .all(except: [])
            try await Task.sleep(nanoseconds: 1_500_000_000)
        case "ended", "warning", "backup":
            guard let item = before.sessions.first, before.sessions.count == 1, item.mode == .hard, item.allowedApplications.isEmpty,
                  item.timing().isExpired, Date() >= item.endTime else {
                throw ZenError("An expired synthetic record is required")
            }
            observed["injectedAt"] = Date().timeIntervalSince1970
            let monitor = ZenMonitor()
            if step == "ended" {
                monitor.intervalDidEnd(for: DeviceActivityScheduler.name(item.id))
            } else if step == "warning" {
                monitor.intervalWillStartWarning(for: DeviceActivityScheduler.recoveryName(item.id))
            } else {
                monitor.intervalDidStart(for: DeviceActivityScheduler.recoveryName(item.id))
            }
        default:
            break
        }
        let current = try ZenEngine.snapshot()
        observed["after"] = settings()
        observed["phaseAfter"] = current.phase.rawValue
        observed["sessionsAfter"] = current.sessions.count
        if let item = before.sessions.first ?? current.sessions.first {
            observed["id"] = item.id.uuidString
            observed["deadline"] = item.endTime.timeIntervalSince1970
            observed["start"] = item.startTime.timeIntervalSince1970
            observed["tokens"] = item.allowedApplications.count
        }
        observed["events"] = current.events.map(\.message)
        observed["finished"] = Date().timeIntervalSince1970
        try JSONSerialization.data(withJSONObject: observed, options: [.sortedKeys]).write(to: target, options: .atomic)
    }
}
#else
#error("Use only the temporary simulator created by the cleanup test")
#endif
