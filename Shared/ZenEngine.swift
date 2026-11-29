import DeviceActivity
#if !ZEN_MONITOR
import FamilyControls
#endif
import Foundation
import ManagedSettings
import os

#if !ZEN_MONITOR
extension AuthorizationStatus {
    var permitsZenSessions: Bool {
        if self == .approved { return true }
        // Xcode 26.4 introduced this SDK case with Swift 6.3. The Linux
        // validation double also supplies it for the host regression suite.
        #if compiler(>=6.3) || os(Linux)
        if #available(iOS 26.4, *), self == .approvedWithDataAccess { return true }
        #endif
        return false
    }
}
#endif

private enum ManagedSettingsController {
    private static let name = ManagedSettingsStore.Name("zen.sessions")

    static func policy(for sessions: [ZenSession], at now: Date) -> Set<ApplicationToken>? {
        let active = sessions.filter { !$0.timing(at: now).isExpired }
        return ZenPolicy.allowedApplications(active.map(\.allowedApplications))
    }

    // This getter describes the value in this app group's named store.
    // It cannot prove what SpringBoard currently enforces on another app.
    static func isConfigured(for desired: Set<ApplicationToken>?) -> Bool {
        switch ManagedSettingsStore(named: name).shield.applicationCategories {
        case nil: return desired == nil
        case .all(let configured)?: return configured == desired
        default: return false
        }
    }

    static func apply(_ sessions: [ZenSession]) {
        let store = ManagedSettingsStore(named: name)
        if let allowed = policy(for: sessions, at: Date()) {
            store.shield.applicationCategories = .all(except: allowed)
        } else {
            store.clearAllSettings()
        }
    }
}

enum ZenEngine {
    private static let log = Logger(subsystem: "ZenPoC", category: "Session")
    private static let maximumSessions = 8

    // Observation only. This entry point deliberately does not fix stale state.
    static func snapshot() throws -> ZenSnapshot {
        try SessionPersistence.withLock { observed(try SessionPersistence.load($0)) }
    }

    private static func observed(_ stored: ZenSnapshot) -> ZenSnapshot {
        let now = Date()
        let expired = stored.sessions.contains { $0.timing(at: now).isExpired }
        let policy = ManagedSettingsController.policy(for: stored.sessions, at: now)
        let configured = ManagedSettingsController.isConfigured(for: policy)
        guard expired || !configured else { return stored }
        var observation = stored
        observation.phase = .recovering
        observation.record("READBACK elapsed_record=\(expired) store_matches_live_policy=\(configured); reconcile required")
        return observation
    }

    #if !ZEN_MONITOR
    static func start(duration: TimeInterval, allowedApplications: Set<ApplicationToken>) throws -> ZenSnapshot {
        guard duration.isFinite, (30...7200).contains(duration) else {
            throw ZenError("会话时长必须介于 30 秒和 120 分钟之间。")
        }
        guard allowedApplications.count <= 50 else {
            throw ZenError("系统的应用例外名单最多支持 50 项。")
        }
        _ = try reconcile(source: "app.beforeStart")
        guard AuthorizationCenter.shared.authorizationStatus.permitsZenSessions else {
            throw ZenError("请先授予 Screen Time 个人授权。")
        }
        let now = Date()
        let session = ZenSession(
            id: UUID(), startTime: now,
            endTime: ZenPolicy.deadline(start: now, duration: duration),
            allowedApplications: allowedApplications
        )
        _ = try transaction { state in
            guard state.sessions.count + state.pending.count < maximumSessions else {
                throw ZenError("同时进行的会话已达上限。")
            }
            state.prepare(session)
        }

        // DeviceActivity may dispatch a callback during registration. Never
        // hold the interprocess ledger lock while calling start/stopMonitoring.
        do {
            try DeviceActivityScheduler.register(session)
            return try transaction { state in
                guard state.pending.contains(where: { $0.id == session.id }),
                      !session.timing().isExpired,
                      AuthorizationCenter.shared.authorizationStatus.permitsZenSessions else {
                    throw ZenError("调度登记期间会话已过期或授权已变化。")
                }
                state.withdraw(session.id)
                state.sessions.append(session)
                state.updatePhase()
                state.record("LOCKED \(session.id) schedule registered; shield requested")
            }
        } catch {
            // Withdraw only this admission. Preserve any earlier commitments.
            _ = try? transaction { state in
                state.withdraw(session.id)
                state.updatePhase(empty: .failedSafe)
                state.record("FAILED_SAFE \(session.id) registration/commit: \(error.localizedDescription)")
            }
            DeviceActivityScheduler.remove(DeviceActivityScheduler.names(session.id))
            throw error
        }
    }

    // Host-only entry point. DeviceActivityCenter must never be queried from an
    // interval callback while the system might be processing a registration.
    static func reconcile(source: String) throws -> ZenSnapshot {
        let previous = (try? snapshot())?.sessions ?? []
        let names = DeviceActivityCenter().activities.filter {
            $0.rawValue.hasPrefix(DeviceActivityScheduler.prefix)
        }
        let registered = Set(names)
        // Only previously committed sessions can be declared missing. A new
        // registration may have completed after the call to .activities.
        let missing = Set(previous.filter { session in
            let expected = session.recoverySchedule == true
                ? DeviceActivityScheduler.names(session.id)
                : [DeviceActivityScheduler.name(session.id)]
            return registered.isDisjoint(with: expected)
        }.map(\.id))
        let approved = AuthorizationCenter.shared.authorizationStatus.permitsZenSessions
        let result = try recover(source: source, ended: nil, missing: missing, authorized: approved)
        let live = Set((result.sessions + result.pending).flatMap { DeviceActivityScheduler.names($0.id) })
        DeviceActivityScheduler.remove(names.filter { !live.contains($0) })
        return result
    }

    #endif

    @discardableResult
    static func monitorStarted(_ activity: DeviceActivityName) throws -> ZenSnapshot {
        try recover(source: "monitor.start.\(activity.rawValue)", ended: nil)
    }

    @discardableResult
    static func monitorEnded(_ activity: DeviceActivityName) throws -> ZenSnapshot {
        try recover(source: "monitor.end.\(activity.rawValue)", ended: activity)
    }

    // Called by the system shield action extension even with the host killed.
    // Only due or failed sessions may be removed; the button cannot cancel one.
    static func reconcileFromShield() throws -> ZenSnapshot {
        try recover(source: "shield.checkDeadline", ended: nil)
    }

    private static func recover(
        source: String, ended: DeviceActivityName?,
        missing: Set<UUID> = [], authorized: Bool = true
    ) throws -> ZenSnapshot {
        try transaction(waitSeconds: ended == nil ? 1 : 3) { state in
            let initialPhase = state.phase
            let now = Date()
            state.phase = .recovering
            state.record("RECOVERING \(source)")
            var failed = false
            for session in state.sessions + state.pending {
                let reason: String
                let timing = session.timing(at: now)
                let isPending = state.pending.contains { $0.id == session.id }
                let primaryEnded = ended == DeviceActivityScheduler.name(session.id)
                let recoveryEnded = ended == DeviceActivityScheduler.recoveryName(session.id)
                if timing.isExpired {
                    state.phase = .expired
                    reason = "EXPIRED clock=\(timing.basis)"
                } else if !authorized || missing.contains(session.id) {
                    reason = "FAILED_SAFE authorization or all registrations lost"
                    failed = true
                } else if recoveryEnded || (primaryEnded && (isPending || session.recoverySchedule != true)) {
                    reason = "FAILED_SAFE early terminal callback without confirmed future wake"
                    failed = true
                } else if isPending && session.endTime.timeIntervalSince(session.startTime) - timing.remaining > 60 {
                    reason = "FAILED_SAFE abandoned registration"
                    failed = true
                } else {
                    if primaryEnded {
                        state.record("EARLY_PRIMARY_END \(session.id) remaining=\(timing.remaining); recovery registered")
                    }
                    continue
                }
                state.sessions.removeAll { $0.id == session.id }
                state.withdraw(session.id)
                let lateness = Int(now.timeIntervalSince(session.endTime))
                state.record("\(reason) \(session.id) deadline_delta_seconds=\(lateness)")
            }
            let emptyPhase: ZenPhase
            if failed || initialPhase == .failedSafe { emptyPhase = .failedSafe }
            else if initialPhase == .idle { emptyPhase = .idle }
            else { emptyPhase = .unlocked }
            state.updatePhase(empty: emptyPhase)
            state.record("\(state.phase.rawValue) shield requested for \(state.sessions.count) active session(s)")
        }
    }

    // Ledger and ManagedSettings are separate resources. Record new locks
    // before imposing them; on removal issue the relaxed policy BEFORE saving
    // the ledger. A future reconcile replays the desired state after interruption.
    private static func transaction(
        waitSeconds: Int = 1, _ change: (inout ZenSnapshot) throws -> Void
    ) throws -> ZenSnapshot {
        do {
            return try SessionPersistence.withLock(waitSeconds: waitSeconds) { url in
                var state: ZenSnapshot
                do {
                    state = try SessionPersistence.load(url)
                } catch {
                    ManagedSettingsController.apply([])
                    if error is DecodingError {
                        try? SessionPersistence.save(failedLedger("unreadable ledger"), to: url)
                    }
                    throw error
                }
                let originalIDs = Set(state.sessions.map(\.id))
                let admission = Date()
                let expiredByWall = state.sessions.filter {
                    admission >= $0.endTime && !$0.timing(at: admission).isExpired
                }
                if !expiredByWall.isEmpty {
                    let currentPolicy = ManagedSettingsController.policy(for: state.sessions, at: admission)
                    if !ManagedSettingsController.isConfigured(for: currentPolicy) {
                        // A reboot can reset the continuous clock and then
                        // accumulate uptime past the old anchor. If this store
                        // is already different, never reseal that ambiguous
                        // wall-expired commitment following a crash or restart.
                        let ids = Set(expiredByWall.map(\.id))
                        state.sessions.removeAll { ids.contains($0.id) }
                        state.updatePhase(empty: .failedSafe)
                        state.record("FAILED_SAFE wall deadline passed; retaining no ambiguous policy for \(ids.count) session(s)")
                    }
                }
                state.refreshClockAnchors(at: admission)
                try change(&state)
                // The deadline of an older rule can pass while ARMING another
                // rule, even when its own end callback has already been lost.
                let now = Date()
                let expired = state.sessions.filter { $0.timing(at: now).isExpired }
                if !expired.isEmpty {
                    state.sessions.removeAll { $0.timing(at: now).isExpired }
                    for session in expired {
                        state.record("EXPIRED \(session.id) during policy commit")
                    }
                    state.updatePhase()
                }
                let removing = !originalIDs.isSubset(of: Set(state.sessions.map(\.id)))
                if removing || state.sessions.isEmpty { ManagedSettingsController.apply(state.sessions) }
                do {
                    try SessionPersistence.save(state, to: url)
                } catch {
                    ManagedSettingsController.apply([])
                    try? SessionPersistence.save(failedLedger("cannot persist ledger"), to: url)
                    throw error
                }
                if !removing && !state.sessions.isEmpty { ManagedSettingsController.apply(state.sessions) }
                return observed(state)
            }
        } catch {
            // Never mutate the store outside the ledger lock. A later recovery
            // interval, host foreground or shield action can retry this operation.
            log.error("Session operation failed: \(error.localizedDescription, privacy: .public)")
            throw error
        }
    }

    private static func failedLedger(_ reason: String) -> ZenSnapshot {
        var state = ZenSnapshot()
        state.phase = .failedSafe
        state.record("FAILED_SAFE \(reason); cleared dedicated store")
        return state
    }
}
