import Foundation
import ManagedSettings

enum ZenPhase: String, Codable {
    case idle = "IDLE"
    case arming = "ARMING"
    case locked = "LOCKED"
    case interrupted = "INTERRUPTED"
    case recovering = "RECOVERING"
    case expired = "EXPIRED"
    case unlocked = "UNLOCKED"
    case failedSafe = "FAILED_SAFE"
}

enum ZenFocusMode: String, Codable, Sendable {
    case custom, hard

    func accepts(exceptionCount: Int) -> Bool {
        switch self {
        case .custom: return (1...50).contains(exceptionCount)
        case .hard: return exceptionCount == 0
        }
    }
}

struct ZenSession: Codable, Identifiable {
    let id: UUID
    let startTime: Date
    let endTime: Date
    private(set) var allowedApplications: Set<ApplicationToken>
    // Pre-Hard ledgers have no mode. An empty or revoked selection must
    // never silently upgrade a custom rule to an all-apps restriction.
    private let focusMode: ZenFocusMode?
    var mode: ZenFocusMode { focusMode ?? .custom }
    var hasValidSelection: Bool { mode.accepts(exceptionCount: allowedApplications.count) }
    let recoverySchedule: Bool?
    // A missing key is an old, app-only commitment. Never opt an existing
    // session into device-wide changes during an update.
    private let strictProtection: Bool?
    var isStrict: Bool { strictProtection == true }
    private(set) var continuousStart: TimeInterval?
    private var anchorRemaining: TimeInterval?
    private var lastContinuousObservation: TimeInterval?

    init(
        id: UUID, startTime: Date, endTime: Date, allowedApplications: Set<ApplicationToken>,
        continuousStart: TimeInterval? = ZenPolicy.continuousTime(), recoverySchedule: Bool? = true,
        strict: Bool = false, mode: ZenFocusMode = .custom
    ) {
        self.id = id
        self.startTime = startTime
        self.endTime = endTime
        self.allowedApplications = allowedApplications
        self.focusMode = mode
        self.continuousStart = continuousStart
        self.recoverySchedule = recoverySchedule
        self.strictProtection = strict
    }

    // Revocation invalidates every token. A reminder of an interrupted
    // commitment never participates in the policy or monitor registration.
    func withoutSelection() -> Self {
        var copy = self
        copy.allowedApplications.removeAll()
        return copy
    }

    struct Timing {
        let remaining: TimeInterval
        let basis: String
        let wallSkew: TimeInterval?
        var isExpired: Bool { remaining <= 0 }
    }

    func timing(at now: Date = Date(), continuous: TimeInterval? = ZenPolicy.continuousTime()) -> Timing {
        let duration = max(0, endTime.timeIntervalSince(startTime))
        // Legacy records and observed clock resets have only their wall deadline
        // and the previously observed remaining budget to guide recovery.
        let untilDeadline = endTime.timeIntervalSince(now)
        let wall = now < startTime ? 0 : max(0, min(duration, untilDeadline))
        guard let anchor = continuousStart, let current = continuous else {
            return Timing(remaining: wall, basis: "legacy-wall", wallSkew: nil)
        }
        let budget = anchorRemaining ?? duration
        let latest = lastContinuousObservation ?? anchor
        if current < latest {
            let previousRemaining = max(0, budget - (latest - anchor))
            return Timing(remaining: min(previousRemaining, wall), basis: "reboot-fallback", wallSkew: nil)
        }
        // A new boot can catch up with the old uptime before the next read.
        // No callback may extend the commitment past its original deadline.
        // A user advancing the wall clock can therefore release it early.
        let signedRemaining = budget - (current - anchor)
        return Timing(
            remaining: max(0, min(signedRemaining, untilDeadline)), basis: "continuous",
            wallSkew: signedRemaining - untilDeadline
        )
    }

    // Only a recovery transaction updates the persisted anchor. The evidence
    // screen can inspect timing without changing the policy or reboot evidence.
    mutating func refreshClockAnchor(at now: Date, continuous: TimeInterval?) -> String? {
        guard let current = continuous else { return nil }
        let value = timing(at: now, continuous: current)
        // Keep any shorter observed budget, including when a clock change
        // is undone later in the same boot.
        if value.basis != "continuous" || (value.wallSkew ?? 0) > 0 {
            continuousStart = current
            anchorRemaining = value.remaining
        }
        lastContinuousObservation = current
        guard value.basis != "continuous" else { return nil }
        return "CLOCK_REANCHOR \(id) basis=\(value.basis) remaining=\(value.remaining)"
    }
}

struct ZenEvent: Codable {
    let time: Date
    let message: String
}

struct ZenSnapshot: Codable {
    // Only committed sessions contribute restrictions. Keep the last committed
    // records visible on read, even when the monitor has missed a deadline.
    var sessions: [ZenSession] = []
    var phase: ZenPhase = .idle
    var events: [ZenEvent] = []
    fileprivate(set) var pending: [ZenSession] = []
    var interrupted: ZenSession?

    var isReady: Bool {
        sessions.isEmpty && pending.isEmpty && interrupted == nil &&
            (phase == .idle || phase == .unlocked || phase == .failedSafe)
    }

    mutating func refreshClockAnchors(at now: Date, continuous: TimeInterval? = ZenPolicy.continuousTime()) {
        for i in sessions.indices {
            if let event = sessions[i].refreshClockAnchor(at: now, continuous: continuous) { record(event) }
        }
        for i in pending.indices {
            if let event = pending[i].refreshClockAnchor(at: now, continuous: continuous) { record(event) }
        }
        if let event = interrupted?.refreshClockAnchor(at: now, continuous: continuous) { record(event) }
    }

    mutating func prepare(_ session: ZenSession) {
        pending.append(session)
        updatePhase()
        record("ARMING \(session.id) deadline=\(session.endTime.timeIntervalSince1970)")
    }

    mutating func withdraw(_ id: UUID) {
        pending.removeAll { $0.id == id }
    }

    mutating func updatePhase(empty: ZenPhase = .unlocked) {
        if !sessions.isEmpty {
            phase = .locked
        } else if !pending.isEmpty {
            phase = .arming
        } else if interrupted != nil {
            phase = .interrupted
        } else {
            phase = empty
        }
    }

    mutating func record(_ message: String) {
        events.append(ZenEvent(time: Date(), message: message))
        if events.count > 256 { events.removeFirst(events.count - 256) }
    }
}

struct ZenError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}
