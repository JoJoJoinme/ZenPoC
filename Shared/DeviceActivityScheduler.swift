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
    static func register(_ session: ZenSession) throws {
        // Short trials use the tail of a >=16-minute interval that is already
        // in progress. Its end is the normal release callback.
        let end = session.endTime
        let start = ZenPolicy.monitorStart(start: session.startTime, end: end)
        let primary = try schedule(start: start, end: end)
        let recoveryStart = end.addingTimeInterval(60)
        let recovery = try schedule(start: recoveryStart, end: recoveryStart.addingTimeInterval(16 * 60))
        guard start <= Date(), Date() < end else {
            throw ZenError("注册期间会话已过期或系统时间变化。")
        }

        // Both registrations must succeed before the caller commits a shield.
        // On partial registration or failed commit the caller stops both IDs.
        let center = DeviceActivityCenter()
        try center.startMonitoring(name(session.id), during: primary)
        try center.startMonitoring(recoveryName(session.id), during: recovery)
    }

    private static func schedule(start: Date, end: Date) throws -> DeviceActivitySchedule {
        let schedule = DeviceActivitySchedule(
            intervalStart: ZenPolicy.scheduleComponents(for: start),
            intervalEnd: ZenPolicy.scheduleComponents(for: end),
            repeats: false
        )
        guard let interval = schedule.nextInterval,
              abs(interval.start.timeIntervalSince(start)) < 1,
              abs(interval.end.timeIntervalSince(end)) < 1 else {
            throw ZenError("系统未返回预期的一次性调度区间，本次会话未锁定。")
        }
        return schedule
    }

    static func remove(_ names: [DeviceActivityName]) {
        if !names.isEmpty { DeviceActivityCenter().stopMonitoring(names) }
    }
    #endif
}
