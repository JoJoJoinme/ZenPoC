import Combine
import FamilyControls
import Foundation
import ManagedSettings

// Disk work and interaction with the extensions must not block the main actor.
private actor SessionClient {
    func read() throws -> ZenSnapshot { try ZenEngine.snapshot() }

    func start(seconds: Int, exceptions: Set<ApplicationToken>) async throws -> ZenSnapshot {
        try await ZenEngine.start(duration: TimeInterval(seconds), allowedApplications: exceptions)
    }

    func recover(source: String, revoked: Bool) async throws -> ZenSnapshot {
        try await ZenEngine.reconcile(source: source, revoked: revoked)
    }

    func eraseHistory() throws -> ZenSnapshot { try ZenEngine.eraseHistory() }
}

@MainActor
final class SessionModel: ObservableObject {
    @Published private(set) var snapshot: ZenSnapshot?
    @Published private(set) var readError: String?
    @Published private(set) var authorizationError: String?
    @Published private(set) var requestingAccess = false
    @Published private(set) var busy = false
    private let client = SessionClient()
    private var revision = 0
    private var attemptedRestore = false
    private var revocationPending = false
    private var lastCheck: TimeInterval?

    func authorizationChanged(_ status: AuthorizationStatus) {
        if status == .denied { revocationPending = true }
        if status.permitsZenSessions { authorizationError = nil }
        lastCheck = nil
    }

    func requestAccess() async {
        guard !requestingAccess else { return }
        attemptedRestore = true
        requestingAccess = true
        defer { requestingAccess = false }
        do {
            try await AuthorizationCenter.shared.requestAuthorization(for: .individual)
            authorizationError = nil
        } catch {
            authorizationError = "未能确认权限。请检查「设置」中的屏幕使用时间，稍后再试。"
        }
        let status = AuthorizationCenter.shared.authorizationStatus
        authorizationChanged(status)
        await read(foregroundEntry: true, revoked: status == .denied)
    }

    func read(foregroundEntry: Bool, revoked: Bool) async {
        if revoked { revocationPending = true }
        guard !busy else { return }
        let observedRevision = revision
        do {
            let value = try await client.read()
            guard observedRevision == revision else { return }
            let staleAdmission = value.pending.contains {
                $0.endTime.timeIntervalSince($0.startTime) - $0.timing().remaining > 60 || $0.timing().isExpired
            }
            let active = !value.sessions.isEmpty || !value.pending.isEmpty
            let periodic = (ZenPolicy.continuousTime() ?? 0) - (lastCheck ?? -30) >= 30
            if value.phase == .recovering || staleAdmission ||
                (active && (foregroundEntry || revocationPending || periodic)) {
                await recover(source: "app.foregroundRecovery")
            } else {
                snapshot = value
                readError = nil
                if !active { revocationPending = false }
            }
            // Deadline processing above always runs first, even if the
            // authorization sheet or an iCloud request takes a long time.
            if !attemptedRestore, !requestingAccess,
               AuthorizationCenter.shared.authorizationStatus == .notDetermined,
               snapshot?.sessions.contains(where: { !$0.timing().isExpired }) == true {
                attemptedRestore = true
                Task { await self.requestAccess() }
            }
        } catch {
            guard observedRevision == revision else { return }
            snapshot = nil
            readError = error.localizedDescription
            await recover(source: "app.foregroundRecovery")
        }
    }

    func start(seconds: Int, exceptions: Set<ApplicationToken>) async throws {
        guard !busy, !revocationPending else { throw ZenError("正在核对专注状态，请稍后重试。") }
        revision += 1
        busy = true
        defer { busy = false }
        do {
            snapshot = try await client.start(seconds: seconds, exceptions: exceptions)
            lastCheck = ZenPolicy.continuousTime()
            readError = nil
        } catch {
            snapshot = try? await client.read()
            if snapshot == nil { readError = "暂时无法读取专注状态，请重试。" }
            throw error
        }
    }

    func recover(source: String = "app.manualRecovery") async {
        guard !busy else { return }
        revision += 1
        busy = true
        defer { busy = false }
        let revoked = revocationPending
        do {
            snapshot = try await client.recover(source: source, revoked: revoked)
            if revoked { revocationPending = false }
            lastCheck = ZenPolicy.continuousTime()
            readError = nil
        } catch is CancellationError {
            lastCheck = nil
        } catch {
            snapshot = nil
            readError = error.localizedDescription
        }
    }

    func eraseHistory() async throws {
        guard !busy else { throw ZenError("正在核对专注状态，请稍后重试。") }
        revision += 1
        busy = true
        defer { busy = false }
        snapshot = try await client.eraseHistory()
    }
}
