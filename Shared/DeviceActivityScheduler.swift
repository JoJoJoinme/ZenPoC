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
    // Aim for two attempts *inside* the first minute after expiry, at
    // +15 and +45, leaving some budget for wake-up and store propagation.
    // Only the original deadline authorizes normal release.
    static let recoveryDelay: TimeInterval = 45
    static let warningSeconds = 30
    static func windows(for session: ZenSession) -> (primary: DateInterval, recovery: DateInterval) {
        // Short trials use the tail of a >=16-minute interval already in progress.
        let end = session.endTime
        let primary = DateInterval(start: ZenPolicy.monitorStart(start: session.startTime, end: end), end: end)
        let recovery = DateInterval(start: end.addingTimeInterval(recoveryDelay), duration: 16 * 60)
        return (primary, recovery)
    }

    static func makeSchedule(_ window: DateInterval) -> DeviceActivitySchedule {
        let components = ZenPolicy.scheduleComponents(for: window)
        return DeviceActivitySchedule(
            intervalStart: components.start,
            intervalEnd: components.end,
            repeats: false, warningTime: DateComponents(second: warningSeconds)
        )
    }

    static func matches(_ interval: DateInterval?, window: DateInterval) -> Bool {
        guard let interval = interval else { return false }
        return abs(interval.start.timeIntervalSince(window.start)) < 1 &&
            abs(interval.end.timeIntervalSince(window.end)) < 1
    }

    static func registered() -> Set<DeviceActivityName> {
        Set(DeviceActivityCenter().activities.filter { $0.rawValue.hasPrefix(prefix) })
    }

    static func expected(_ session: ZenSession) -> Set<DeviceActivityName> {
        session.recoverySchedule == true ? Set(names(session.id)) : [name(session.id)]
    }

    // Registration can synchronously trigger the extension. Both the IPC and
    // the bounded visibility checks must run outside the ledger lock.
    @discardableResult
    static func ensureRegistered(_ session: ZenSession, known: Set<DeviceActivityName>) async throws
        -> Set<DeviceActivityName> {
        let required = expected(session)
        var missing = required.subtracting(known)
        if missing.isEmpty { return [] }
        let windows = windows(for: session)
        let center = DeviceActivityCenter()
        for (id, window) in [(name(session.id), windows.primary), (recoveryName(session.id), windows.recovery)]
            where missing.contains(id) {
            let schedule = makeSchedule(window)
            guard !session.timing().isExpired, windows.primary.start <= Date(),
                  matches(schedule.nextInterval, window: window) else {
                throw ZenError("系统时间发生变化或无法安排到期恢复。请检查日期与时间后重试。")
            }
            do {
                try center.startMonitoring(id, during: schedule)
            } catch {
                // Another foreground pass may have restored the same ID.
                if !registered().contains(id) {
                    throw ZenError("系统未能安排到期恢复。请检查屏幕使用时间权限后重试。")
                }
            }
        }
        let attempted = missing
        for delay in [0, 50, 150, 300] {
            if delay > 0 { try await Task.sleep(nanoseconds: UInt64(delay) * 1_000_000) }
            missing = required.subtracting(registered())
            if missing.isEmpty { return attempted }
        }
        throw ZenError("未能确认到期恢复安排，请稍后重试。")
    }

    static func remove(_ names: [DeviceActivityName]) {
        if !names.isEmpty { DeviceActivityCenter().stopMonitoring(names) }
    }
    #endif
}
