import Combine
import FamilyControls
import Foundation
import ManagedSettings
#if canImport(UIKit)
import UIKit
#endif

// Give an in-progress write a chance to release the interprocess file lock
// if the user immediately switches apps. This is not a background timer.
@MainActor
private final class WriteWindow {
    #if canImport(UIKit)
    private var task = UIBackgroundTaskIdentifier.invalid
    init() {
        task = UIApplication.shared.beginBackgroundTask(withName: "Finish Zen session update") { [weak self] in
            Task { @MainActor in self?.finish() }
        }
    }
    #endif

    func finish() {
        #if canImport(UIKit)
        guard task != .invalid else { return }
        let active = task
        task = .invalid
        UIApplication.shared.endBackgroundTask(active)
        #endif
    }
}

// Disk work and interaction with the extensions must not block the main actor.
// The SDK does not declare ApplicationToken Sendable. Separate UI tokens
// from the worker using the same Codable representation as persistence.
// The client retains no snapshots, transferring each result exactly once.
private actor SessionClient {
    func read() throws -> sending ZenSnapshot { try ZenEngine.snapshot() }

    func start(seconds: Int, encodedSelection: Data, strict: Bool, mode: ZenFocusMode,
               resuming: UUID?) async throws -> sending ZenSnapshot {
        let exceptions = try JSONDecoder().decode(Set<ApplicationToken>.self, from: encodedSelection)
        return try await ZenEngine.start(duration: TimeInterval(seconds), allowedApplications: exceptions,
                                         strict: strict, mode: mode, resuming: resuming)
    }

    func recover(source: String, revoked: Bool) async throws -> sending ZenSnapshot {
        try await ZenEngine.reconcile(source: source, revoked: revoked)
    }

    func eraseHistory() throws -> sending ZenSnapshot { try ZenEngine.eraseHistory() }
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
            // The monitor clears settings without synchronously calling
            // back into DeviceActivityCenter. Retire any surviving backup
            // registrations on the next authorized foreground entry.
            let retireMonitors = foregroundEntry && !active && value.phase != .idle &&
                AuthorizationCenter.shared.authorizationStatus.permitsZenSessions
            if value.phase == .recovering || staleAdmission || retireMonitors ||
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

    func start(seconds: Int, exceptions: Set<ApplicationToken>, strict: Bool = false,
               mode: ZenFocusMode = .custom, resuming: UUID? = nil) async throws {
        guard !busy, !revocationPending else { throw ZenError("正在核对专注状态，请稍后重试。") }
        revision += 1
        busy = true
        let window = WriteWindow()
        defer {
            window.finish()
            busy = false
        }
        do {
            let selection = try JSONEncoder().encode(exceptions)
            let committed = try await client.start(seconds: seconds, encodedSelection: selection,
                                                   strict: strict, mode: mode, resuming: resuming)
            snapshot = committed
            lastCheck = ZenPolicy.continuousTime()
            readError = nil
        } catch {
            let previous = try? await client.read()
            snapshot = previous
            if snapshot == nil { readError = "暂时无法读取专注状态，请重试。" }
            throw error
        }
    }

    func recover(source: String = "app.manualRecovery") async {
        guard !busy else { return }
        revision += 1
        busy = true
        let window = WriteWindow()
        defer {
            window.finish()
            busy = false
        }
        let revoked = revocationPending
        do {
            let recovered = try await client.recover(source: source, revoked: revoked)
            snapshot = recovered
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
        let window = WriteWindow()
        defer {
            window.finish()
            busy = false
        }
        let erased = try await client.eraseHistory()
        snapshot = erased
    }
}

#if DEBUG || ZEN_ACCEPTANCE || os(Linux)
// A read-only interpretation of the existing local log. This never runs
// reconciliation. A callback timestamp cannot certify the time of access.
extension ZenSnapshot {
    var expirySummary: String {
        switch phase {
        case .interrupted: return "检测到撤权。本轮已中断，未恢复前没有 Zen 限制。"
        case .failedSafe: return "本轮曾中断或未能完成，不能记作自动恢复。"
        case .recovering: return "正在核对限制，暂不能判断到期处理方式。"
        case .locked, .arming: return "专注尚未结束。请在到期后先试受限 App，再查看记录。"
        case .idle, .expired: return "还没有完整的到期记录。"
        case .unlocked: break
        }
        // Never borrow an older session's result when the current log is
        // truncated, cleared, or contains an unrecognized event format.
        let unknown = "缺少完整的到期记录。请按手机上的实际表现填写。"
        var delta: Int?
        for event in events.reversed() {
            let message = event.message
            if message.hasPrefix("COMMIT ") || message.hasPrefix("ARMING ") ||
                message.hasPrefix("FAILED_SAFE ") || message.hasPrefix("INTERRUPTED") {
                return unknown
            }
            if message.hasPrefix("EXPIRED ") {
                guard delta == nil, let last = message.split(separator: " ").last,
                      last.hasPrefix("deadline_delta_seconds="),
                      let seconds = Int(last.dropFirst("deadline_delta_seconds=".count)) else { return unknown }
                delta = seconds
            } else if message.hasPrefix("RECOVERING "), let seconds = delta {
                let source: String
                if message.hasPrefix("RECOVERING monitor.willStart.zen.session.recovery.") {
                    source = "系统发来备用预警"
                } else if message.hasPrefix("RECOVERING monitor.start.zen.session.recovery.") {
                    source = "系统启动备用监控"
                } else if message.hasPrefix("RECOVERING monitor.") {
                    source = "监控扩展收到系统回调"
                } else if message == "RECOVERING shield.checkDeadline" {
                    source = "点屏蔽页按钮后核对"
                } else if message.hasPrefix("RECOVERING app.") {
                    source = "Zen 主程序核对"
                } else {
                    return unknown
                }
                let timing: String
                if seconds == 0 { timing = "在原定截止附近" }
                else if seconds < 0 { timing = "比原定截止早约 \(seconds.magnitude) 秒" }
                else { timing = "在原定截止后约 \(seconds) 秒" }
                return "\(source)，\(timing)处理了到期。"
            }
        }
        return unknown
    }
}
#endif
