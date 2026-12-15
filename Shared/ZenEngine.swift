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
        #if compiler(>=6.3) || os(Linux)
        if #available(iOS 26.4, *), self == .approvedWithDataAccess { return true }
        #endif
        return false
    }
}
#endif

private enum ManagedSettingsController {
    // Name is not Sendable in the Apple SDK. Recreate this small value
    // for each access while retaining the same named system store.
    private static var name: ManagedSettingsStore.Name { .init("zen.sessions") }

    struct Policy {
        let allowed: Set<ApplicationToken>?
        let strict: Bool
        let blockWeb: Bool
    }

    static func policy(for sessions: [ZenSession], at now: Date) -> Policy {
        let active = sessions.filter { $0.hasValidSelection && !$0.timing(at: now).isExpired }
        return Policy(allowed: ZenPolicy.allowedApplications(active.map(\.allowedApplications)),
                      strict: active.contains(where: \.isStrict),
                      blockWeb: active.contains { $0.mode == .hard })
    }

    // This only checks our named store. iOS decides effective restrictions.
    static func isConfigured(for desired: Policy) -> Bool {
        let store = ManagedSettingsStore(named: name)
        #if compiler(>=6.3) || os(Linux)
        if #available(iOS 26.5, *), desired.allowed != nil && !store.isActive { return false }
        #endif
        return contentsMatch(store, desired)
    }

    private static func webMatches(_ store: ManagedSettingsStore, block: Bool) -> Bool {
        if !block {
            return store.shield.webDomainCategories == nil && store.webContent.blockedByFilter == nil
        }
        guard case .all(let shieldExceptions)? = store.shield.webDomainCategories,
              case .all(let filterExceptions)? = store.webContent.blockedByFilter else { return false }
        return shieldExceptions.isEmpty && filterExceptions.isEmpty
    }

    private static func contentsMatch(_ store: ManagedSettingsStore, _ desired: Policy) -> Bool {
        let requested: Bool? = desired.strict ? true : nil
        guard store.application.denyAppRemoval == requested,
              store.dateAndTime.requireAutomaticDateAndTime == requested,
              webMatches(store, block: desired.blockWeb) else { return false }
        switch store.shield.applicationCategories {
        case nil: return desired.allowed == nil
        case .all(let configured)?: return configured == desired.allowed
        default: return false
        }
    }

    // Synchronous, off the main actor. Keep the entire bounded readback well
    // below the shortest ledger timeout. Never wait on DeviceActivity here.
    @discardableResult
    static func apply(_ sessions: [ZenSession], force: Bool = false) -> Bool {
        let desired = policy(for: sessions, at: Date())
        if !force && isConfigured(for: desired) { return true }
        let store = ManagedSettingsStore(named: name)
        if let allowed = desired.allowed {
            // Both constraints are device-wide. Write nil when the last
            // strict rule ends, even if an app-only rule remains active.
            let requested: Bool? = desired.strict ? true : nil
            store.application.denyAppRemoval = requested
            store.dateAndTime.requireAutomaticDateAndTime = requested
            store.shield.applicationCategories = .all(except: allowed)
            // Safari can remain launchable. Shield web domains and let iOS
            // filter web content as well, without collecting browsing history.
            store.shield.webDomainCategories = desired.blockWeb ? .all(except: []) : nil
            store.webContent.blockedByFilter = desired.blockWeb ? .all(except: []) : nil
        } else {
            // Disable the store independently of deleting its stale policy.
            // If deletion lags, never reactivate it until the new allowlist
            // can be read back. Older iOS versions still get a clear request.
            #if compiler(>=6.3) || os(Linux)
            if #available(iOS 26.5, *), store.isActive { store.isActive = false }
            #endif
            store.clearAllSettings()
        }
        for delay in [0.0, 0.02, 0.05, 0.10] {
            if delay > 0 { Thread.sleep(forTimeInterval: delay) }
            #if compiler(>=6.3) || os(Linux)
            if #available(iOS 26.5, *), desired.allowed != nil, !store.isActive,
               contentsMatch(store, desired) {
                store.isActive = true
            }
            #endif
            if isConfigured(for: desired) { return true }
        }
        // Don't keep stale web or device-wide constraints to preserve a
        // weaker rule. A later pass can restore it once the old requests clear.
        let staleStrict = !desired.strict && (store.application.denyAppRemoval == true ||
                                              store.dateAndTime.requireAutomaticDateAndTime == true)
        let staleWeb = !desired.blockWeb && !webMatches(store, block: false)
        if desired.allowed != nil, staleStrict || staleWeb {
            #if compiler(>=6.3) || os(Linux)
            if #available(iOS 26.5, *), store.isActive { store.isActive = false }
            #endif
            store.clearAllSettings()
        }
        return false
    }
}

enum ZenEngine {
    private static let log = Logger(subsystem: "ZenPoC", category: "Session")
    private static let maximumSessions = 8

    // Observation only. Never let the evidence screen silently repair a miss.
    static func snapshot() throws -> ZenSnapshot {
        try SessionPersistence.withLock { observed(try SessionPersistence.load($0, observing: true)) }
    }

    private static func observed(_ stored: ZenSnapshot) -> ZenSnapshot {
        let now = Date()
        let expired = stored.sessions.contains { $0.timing(at: now).isExpired } ||
            stored.interrupted?.timing(at: now).isExpired == true
        let policy = ManagedSettingsController.policy(for: stored.sessions, at: now)
        let configured = ManagedSettingsController.isConfigured(for: policy)
        guard expired || !configured || stored.sessions.contains(where: { !$0.hasValidSelection }) else { return stored }
        var observation = stored
        observation.phase = .recovering
        observation.record("READBACK elapsed_record=\(expired) store_matches_live_policy=\(configured)")
        return observation
    }

    #if !ZEN_MONITOR
    // The SDK's AuthorizationStatus is not Sendable. Keep the SDK value
    // on the main actor and cross the boundary with one immutable decision.
    private enum Access: Sendable {
        case granted, denied, unknown
        var permitsZenSessions: Bool { self == .granted }
    }

    @MainActor private static var authorization: Access {
        let status = AuthorizationCenter.shared.authorizationStatus
        if status.permitsZenSessions { return .granted }
        return status == .denied ? .denied : .unknown
    }

    static func start(duration: TimeInterval, allowedApplications: sending Set<ApplicationToken>,
                      strict: Bool = false, mode: ZenFocusMode = .custom,
                      resuming: UUID? = nil) async throws -> sending ZenSnapshot {
        guard duration.isFinite, (30...7200).contains(duration) else {
            throw ZenError("请选择有效的专注时长。")
        }
        guard mode.accepts(exceptionCount: allowedApplications.count) else {
            if mode == .hard { throw ZenError("Hard 专注不允许保留自选 App。") }
            throw ZenError("请至少保留一个具体 App，最多可选 50 个。")
        }
        let previous = try await reconcile(source: "app.beforeStart")
        guard previous.phase != .recovering, previous.pending.isEmpty else {
            throw ZenError("正在核对上一次专注，请稍后再试。")
        }
        let initialAccess = await authorization
        guard initialAccess.permitsZenSessions else {
            if initialAccess == .denied && !previous.sessions.isEmpty {
                _ = try await reconcile(source: "app.revokedBeforeStart", revoked: true)
            }
            throw ZenError("请先允许访问屏幕使用时间。")
        }
        let now = Date()
        let end: Date
        if let original = previous.interrupted {
            guard resuming == original.id, strict, mode == original.mode else {
                throw ZenError("严格专注已中断。请按原模式和原定时间继续。")
            }
            // A stale sheet or a different chosen duration cannot renew,
            // shorten or downgrade an interrupted commitment.
            let remaining = original.timing(at: now).remaining
            end = min(original.endTime, ZenPolicy.deadline(start: now, duration: remaining))
            guard end.timeIntervalSince(now) >= 30 else {
                throw ZenError("剩余不足 30 秒，请等待原定时段结束。本次不会重新施加限制。")
            }
        } else {
            guard resuming == nil else { throw ZenError("原定时段已结束，无需恢复。") }
            end = ZenPolicy.deadline(start: now, duration: duration)
        }
        let session = ZenSession(
            id: UUID(), startTime: now,
            endTime: end, allowedApplications: allowedApplications, strict: strict, mode: mode
        )
        _ = try transaction { state in
            guard state.interrupted?.id == resuming, state.pending.isEmpty, state.sessions.count < maximumSessions else {
                throw ZenError("暂时无法添加专注，请稍后再试。")
            }
            try checkOverlap(session, state: state)
            state.prepare(session)
        }

        var revokedDuringStart = false
        do {
            try await DeviceActivityScheduler.ensureRegistered(session, known: [])
            let afterRegistration = await authorization
            guard afterRegistration.permitsZenSessions else {
                revokedDuringStart = afterRegistration == .denied
                throw ZenError("权限已变化，请重新授权后再次确认。")
            }
            let result = try transaction(admitting: session.id) { state in
                guard state.interrupted?.id == resuming,
                      let pending = state.pending.first(where: { $0.id == session.id }),
                      !pending.timing().isExpired else {
                    throw ZenError("本次专注已过期，请重新开始。")
                }
                try checkOverlap(pending, state: state)
                state.withdraw(session.id)
                state.interrupted = nil
                state.sessions.append(pending)
                state.updatePhase()
                state.record("COMMIT \(session.id) primary and backup confirmed")
            }
            guard result.phase == .locked, result.sessions.contains(where: { $0.id == session.id }) else {
                throw ZenError("未能确认屏蔽设置，本次专注没有开始。请检查权限后重试。")
            }
            if await authorization == .denied {
                revokedDuringStart = true
                throw ZenError("屏幕使用时间权限已关闭，请重新授权后再次确认。")
            }
            return result
        } catch {
            // A confirmed revocation also invalidates older committed rules.
            // Do not roll back just the pending rule and reinstall old tokens.
            let latest = await authorization
            let cleaned: ZenSnapshot?
            if revokedDuringStart || latest == .denied {
                cleaned = try? await reconcile(source: "app.revokedDuringStart", revoked: true)
            } else {
                cleaned = try? transaction(canImpose: latest.permitsZenSessions) { state in
                    state.withdraw(session.id)
                    state.sessions.removeAll { $0.id == session.id }
                    state.updatePhase(empty: .failedSafe)
                    state.record("FAILED_SAFE \(session.id) admission cancelled")
                }
            }
            if let cleaned, cleaned.phase != .recovering {
                DeviceActivityScheduler.remove(DeviceActivityScheduler.names(session.id))
            }
            throw error
        }
    }

    private static func checkOverlap(_ session: ZenSession, state: ZenSnapshot) throws {
        // Only a standalone, explicitly selected Hard session may have
        // zero exceptions. Never create the same result by stacking rules.
        if session.mode == .hard || state.sessions.contains(where: { $0.mode == .hard }) {
            guard state.sessions.isEmpty else { throw ZenError("Hard 专注不能与其他专注同时进行。") }
            return
        }
        if let shared = ManagedSettingsController.policy(for: state.sessions + [session], at: Date()).allowed,
           shared.isEmpty {
            throw ZenError("专注时段重叠时，至少要保留一个共同允许的 App。")
        }
    }

    // Reconciliation is host-only. Monitor callbacks never call the service
    // that may itself be waiting for the callback to return.
    static func reconcile(source: String, revoked: Bool = false) async throws -> sending ZenSnapshot {
        let access = await authorization
        let denied = revoked || access == .denied
        let initial = try? snapshot()
        var previous = initial?.sessions ?? []
        // Issuing a release must never depend on a round trip to the
        // DeviceActivity service or on an authorization request succeeding.
        if denied || !access.permitsZenSessions || initial == nil ||
            previous.contains(where: { $0.timing().isExpired }) {
            let after = try recover(source: source, ended: nil, revoked: denied, canImpose: false)
            let tracked = previous + (initial?.pending ?? [])
            let live = Set((after.sessions + after.pending).map(\.id))
            let retired = tracked.filter { !live.contains($0.id) }
            if after.phase != .recovering {
                DeviceActivityScheduler.remove(retired.flatMap { DeviceActivityScheduler.names($0.id) })
            }
            guard !denied, access.permitsZenSessions, !after.sessions.isEmpty else { return after }
            previous = after.sessions
        }
        var names = DeviceActivityScheduler.registered()
        var missing = Set<UUID>()
        var repaired = Set<UUID>()

        if access.permitsZenSessions && !denied {
            for session in previous where !session.timing().isExpired {
                let expected = DeviceActivityScheduler.expected(session)
                guard !expected.isSubset(of: names) else { continue }
                // The first system snapshot on launch can be incomplete.
                try await Task.sleep(nanoseconds: 100_000_000)
                let visible = DeviceActivityScheduler.registered()
                names.formUnion(expected.intersection(visible))
                guard !expected.isSubset(of: visible) else { continue }
                names.formUnion(expected)
                do {
                    try await DeviceActivityScheduler.ensureRegistered(session, known: visible)
                    repaired.insert(session.id)
                } catch is CancellationError {
                    throw CancellationError()
                } catch {
                    // After a reboot, the daemon can report a partial registry
                    // before it accepts registrations. An existing strict rule
                    // gets one bounded retry outside the ledger lock. New
                    // commitments still require both wakes before any write.
                    var current = DeviceActivityScheduler.registered()
                    if session.isStrict && !expected.isSubset(of: current) &&
                        session.timing().remaining > 3 {
                        try await Task.sleep(nanoseconds: 1_500_000_000)
                        current = DeviceActivityScheduler.registered()
                        if !expected.isSubset(of: current), !session.timing().isExpired,
                           await authorization.permitsZenSessions {
                            _ = try? await DeviceActivityScheduler.ensureRegistered(session, known: current)
                            try Task.checkCancellation()
                            current = DeviceActivityScheduler.registered()
                        }
                    }
                    if !expected.isSubset(of: current) {
                        missing.insert(session.id)
                    } else {
                        repaired.insert(session.id)
                    }
                }
            }
        }

        let latest = await authorization
        let confirmedDenied = denied || latest == .denied
        // Unknown is not denied. Keep any existing rule, let expired rules
        // go, and never reimpose a missing rule until authorization settles.
        let confirmed = latest.permitsZenSessions && access.permitsZenSessions && !confirmedDenied
        let result = try recover(
            source: source, ended: nil, missing: confirmed ? missing : [],
            repaired: repaired, revoked: confirmedDenied, canImpose: confirmed
        )
        let live = Set((result.sessions + result.pending).flatMap { DeviceActivityScheduler.names($0.id) })
        // If release readback failed, leave the backup wake in place.
        if result.phase != .recovering {
            DeviceActivityScheduler.remove(Array(names.subtracting(live)))
        }
        return result
    }

    static func eraseHistory() throws -> ZenSnapshot {
        try SessionPersistence.withLock { ledger in
            var state = try SessionPersistence.load(ledger)
            state.events.removeAll()
            try SessionPersistence.save(state, to: ledger)
            return observed(state)
        }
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

    @discardableResult
    static func monitorWarning(_ activity: DeviceActivityName, starting: Bool) throws -> ZenSnapshot {
        // The primary ending warning may arrive before expiry. Verify the
        // ledger clock instead of treating any warning as an end signal.
        let kind = starting ? "willStart" : "willEnd"
        return try recover(source: "monitor.\(kind).\(activity.rawValue)", ended: nil)
    }

    static func reconcileFromShield() throws -> ZenSnapshot {
        try recover(source: "shield.checkDeadline", ended: nil)
    }

    private static func recover(
        source: String, ended: DeviceActivityName?, missing: Set<UUID> = [],
        repaired: Set<UUID> = [], revoked: Bool = false, canImpose: Bool = true
    ) throws -> ZenSnapshot {
        try transaction(waitSeconds: ended == nil ? 1 : 3, canImpose: canImpose, revoking: revoked) { state in
            let initialPhase = state.phase
            let now = Date()
            state.phase = .recovering
            state.record("RECOVERING \(source)")
            var failed = false
            if let timer = state.interrupted, timer.timing(at: now).isExpired {
                state.interrupted = nil
                state.record("INTERRUPTED_END \(timer.id) no active restrictions")
                failed = true
            }
            for session in state.sessions + state.pending {
                let reason: String
                let timing = session.timing(at: now)
                let isPending = state.pending.contains { $0.id == session.id }
                let primaryEnded = ended == DeviceActivityScheduler.name(session.id)
                let recoveryEnded = ended == DeviceActivityScheduler.recoveryName(session.id)
                if timing.isExpired {
                    state.phase = .expired
                    reason = "EXPIRED clock=\(timing.basis)"
                } else if revoked {
                    if session.isStrict && !isPending &&
                        timing.remaining > (state.interrupted?.timing(at: now).remaining ?? 0) {
                        state.interrupted = session.withoutSelection()
                    }
                    reason = "INTERRUPTED revoked access, discarded selection"
                    failed = true
                } else if missing.contains(session.id) || !session.hasValidSelection {
                    reason = "FAILED_SAFE invalid allowlist or unrepairable registration"
                    failed = true
                } else if recoveryEnded || (primaryEnded && (isPending || session.recoverySchedule != true)) {
                    reason = "FAILED_SAFE early terminal callback without confirmed future wake"
                    failed = true
                } else if isPending && session.endTime.timeIntervalSince(session.startTime) - timing.remaining > 60 {
                    reason = "FAILED_SAFE abandoned registration"
                    failed = true
                } else {
                    if repaired.contains(session.id) { state.record("REPAIRED \(session.id) registration confirmed") }
                    if primaryEnded {
                        state.record("EARLY_PRIMARY_END \(session.id) remaining=\(timing.remaining) backup unverified")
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
            state.record("\(state.phase.rawValue) active=\(state.sessions.count)")
        }
    }

    // New commitments are journaled before imposing a restriction. At expiry,
    // relax the policy before forgetting it. Confirmed revocation invalidates
    // the tokens immediately, so persist that withdrawal before any store IPC.
    private static func transaction(
        waitSeconds: Int = 1, admitting: UUID? = nil, canImpose: Bool = true,
        revoking: Bool = false,
        _ change: (inout ZenSnapshot) throws -> Void
    ) throws -> ZenSnapshot {
        do {
            return try SessionPersistence.withLock(waitSeconds: waitSeconds) { ledger in
                var state: ZenSnapshot
                do {
                    state = try SessionPersistence.load(ledger)
                } catch {
                    if SessionPersistence.awaitingUnlock(error) { throw error }
                    ManagedSettingsController.apply([], force: true)
                    if error is DecodingError {
                        try? SessionPersistence.save(failedLedger("unreadable ledger"), to: ledger)
                    }
                    throw error
                }
                if revoking && (!state.sessions.isEmpty || !state.pending.isEmpty) {
                    ledger.invalidate()
                }
                let originalIDs = Set(state.sessions.map(\.id))
                state.refreshClockAnchors(at: Date())
                let originalInterruption = state.interrupted
                try change(&state)
                let now = Date()
                let expired = state.sessions.filter { $0.timing(at: now).isExpired }
                if !expired.isEmpty {
                    state.sessions.removeAll { $0.timing(at: now).isExpired }
                    for session in expired { state.record("EXPIRED \(session.id) during commit") }
                    state.updatePhase()
                }
                let removing = !originalIDs.isSubset(of: Set(state.sessions.map(\.id)))
                if revoking {
                    // Termination during clearAllSettings must never allow
                    // a queued callback to replay voided selections. If the
                    // clear is interrupted, the next pass has an empty policy
                    // and can retry cleanup without reauthorizing.
                    try saveOrRelease(state, to: ledger)
                    ManagedSettingsController.apply([], force: removing)
                    return observed(state)
                }
                if admitting == nil && (removing || state.sessions.isEmpty) {
                    ManagedSettingsController.apply(state.sessions, force: removing)
                }
                try saveOrRelease(state, to: ledger)
                if let id = admitting {
                    // A failed readback must never look like a successful start.
                    // Undo this admission while the original lock is still held.
                    let confirmed = ManagedSettingsController.apply(state.sessions)
                    if !confirmed || observed(state).phase != .locked {
                        let admission = state.sessions.first { $0.id == id }
                        state.sessions.removeAll { $0.id == id }
                        state.interrupted = originalInterruption
                        state.updatePhase(empty: .failedSafe)
                        state.record("FAILED_SAFE \(id) unconfirmed store write")
                        // A delayed write can still be in flight even when a
                        // read currently looks identical to the previous rule.
                        ManagedSettingsController.apply(state.sessions, force: true)
                        try saveOrRelease(state, to: ledger)
                        if admission?.mode == .hard {
                            throw ZenError("未能确认全部限制，Hard 专注没有开始。请返回首页核对 App 和网页能否正常使用。")
                        }
                        if admission?.isStrict == true {
                            throw ZenError("未能确认屏蔽、防删除或自动时间设置，严格专注没有开始。请返回首页核对。")
                        }
                        throw ZenError("未能确认屏蔽设置，本次专注没有开始。请检查权限后重试。")
                    }
                } else if canImpose && !removing && !state.sessions.isEmpty {
                    ManagedSettingsController.apply(state.sessions)
                }
                return observed(state)
            }
        } catch {
            log.error("Session operation failed: \(error.localizedDescription, privacy: .private)")
            throw error
        }
    }

    private static func saveOrRelease(_ state: ZenSnapshot, to ledger: SessionPersistence.Ledger) throws {
        do {
            try SessionPersistence.save(state, to: ledger)
        } catch {
            ledger.discardAfterSaveFailure()
            ManagedSettingsController.apply([], force: true)
            try? SessionPersistence.save(failedLedger("cannot persist ledger"), to: ledger)
            throw error
        }
    }

    private static func failedLedger(_ reason: String) -> ZenSnapshot {
        var state = ZenSnapshot()
        state.phase = .failedSafe
        state.record("FAILED_SAFE \(reason); requested store clearance")
        return state
    }
}
