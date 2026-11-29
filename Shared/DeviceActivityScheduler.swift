import DeviceActivity
import Foundation

enum DeviceActivityScheduler {
    static let prefix = "zen.session."

    static func name(_ id: UUID) -> DeviceActivityName {
        DeviceActivityName(prefix + id.uuidString)
    }

    static func recoveryName(_ id: UUID) -> DeviceActivityName {
        DeviceActivityName(prefix + "recovery." + id.uuidString)
    }

    static func names(_ id: UUID) -> [DeviceActivityName] {
        [name(id), recoveryName(id)]
    }

    #if !ZEN_MONITOR
    static func windows(for session: ZenSession) -> (primary: DateInterval, recovery: DateInterval) {
        // Short trials use the tail of a >=16-minute interval already in progress.
        let end = session.endTime
        let primary = DateInterval(start: ZenPolicy.monitorStart(start: session.startTime, end: end), end: end)
        let recovery = DateInterval(start: end.addingTimeInterval(60), duration: 16 * 60)
        return (primary, recovery)
    }

    static func makeSchedule(_ window: DateInterval) -> DeviceActivitySchedule {
        DeviceActivitySchedule(
            intervalStart: ZenPolicy.scheduleComponents(for: window.start),
            intervalEnd: ZenPolicy.scheduleComponents(for: window.end),
            repeats: false
        )
    }

    static func matches(_ interval: DateInterval?, window: DateInterval) -> Bool {
        guard let interval = interval else { return false }
        return abs(interval.start.timeIntervalSince(window.start)) < 1 &&
            abs(interval.end.timeIntervalSince(window.end)) < 1
    }

    static func register(_ session: ZenSession) throws {
        let windows = windows(for: session)
        let primary = makeSchedule(windows.primary)
        let recovery = makeSchedule(windows.recovery)
        guard matches(primary.nextInterval, window: windows.primary),
              matches(recovery.nextInterval, window: windows.recovery) else {
            throw ZenError("系统未返回预期的一次性调度区间，本次会话未锁定。")
        }
        guard windows.primary.start <= Date(), Date() < windows.primary.end else {
            throw ZenError("注册期间会话已过期或系统时间变化。")
        }

        // Both registrations must succeed before the caller commits a shield.
        // On partial registration or failed commit the caller stops both IDs.
        let center = DeviceActivityCenter()
        try center.startMonitoring(name(session.id), during: primary)
        try center.startMonitoring(recoveryName(session.id), during: recovery)
    }

    static func remove(_ names: [DeviceActivityName]) {
        if !names.isEmpty { DeviceActivityCenter().stopMonitoring(names) }
    }
    #endif
}
