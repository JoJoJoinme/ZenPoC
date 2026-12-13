import Foundation
import ManagedSettings

@main
struct ClockBoundaries {
    static func main() throws {
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = TimeZone(secondsFromGMT: 0)!
        func verify(_ window: DateInterval) {
            let components = ZenPolicy.scheduleComponents(for: window)
            let crossesYear = utc.component(.year, from: window.start) != utc.component(.year, from: window.end)
            let zone = TimeZone(secondsFromGMT: crossesYear ? 6 * 3600 : 0)!
            precondition(components.start.timeZone == zone && components.end.timeZone == zone)
            precondition(components.start.year == components.end.year)
            precondition(components.start.date == window.start && components.end.date == window.end)
            let schedule = DeviceActivityScheduler.makeSchedule(window)
            precondition(DeviceActivityScheduler.matches(schedule.nextInterval, window: window))
        }
        // Exact boundary, a one-second straddle, and the UTC+6 rollover
        // earlier on Dec 31. Check both the main and recovery interval.
        for year in [2027, 2028, 2029] {
            let jan = utc.date(from: DateComponents(year: year, month: 1, day: 1))!
            for offset in [-21600.0, -1005, -1004, -526, -46, -45, -1, 0, 1, 959, 960, 7199, 7200] {
                let end = jan.addingTimeInterval(offset)
                for duration in [300.0, 960, 1800, 3600, 5400, 7200] {
                    let session = ZenSession(id: UUID(), startTime: end.addingTimeInterval(-duration),
                                             endTime: end, allowedApplications: ["Messages"])
                    let pair = DeviceActivityScheduler.windows(for: session)
                    verify(pair.primary)
                    verify(pair.recovery)
                }
            }
        }
        let cases = [
            // US daylight saving gap and fold, leap day, UTC year boundary.
            "2026-03-08T06:50:00Z", "2026-11-01T05:50:00Z",
            "2028-02-29T23:57:00Z", "2026-12-31T23:58:00Z"
        ]
        var windows = 0, changes = 0
        for timestamp in cases {
            let start = ISO8601DateFormatter().date(from: timestamp)!
            for seconds in [30.0, 60, 180, 300, 960, 1800, 3600, 5400, 7200] {
                let end = ZenPolicy.deadline(start: start, duration: seconds)
                let id = UUID()
                let session = ZenSession(id: id, startTime: start, endTime: end,
                                         allowedApplications: ["Messages"], continuousStart: 100)
                let pair = DeviceActivityScheduler.windows(for: session)
                for window in [pair.primary, pair.recovery] {
                    precondition(window.duration >= 960)
                    verify(window)
                    windows += 1
                }
                // Boot change before or after passing the old anchor and
                // forward/backward wall corrections after an observation.
                for oldAnchor in [15.0, 90, 3600, 172800] {
                    for current in [3.0, 16, 100, 3601, 173000] {
                        for skew in [-86400.0, -60, 0, 45, 3600, 86400] {
                            var value = ZenSession(id: id, startTime: start, endTime: end,
                                                   allowedApplications: ["Maps"], continuousStart: oldAnchor)
                            let middle = start.addingTimeInterval(seconds / 2)
                            let reading = value.timing(at: middle, continuous: current)
                            precondition(reading.remaining >= 0 && reading.remaining <= seconds / 2)
                            _ = value.refreshClockAnchor(at: middle, continuous: current)
                            let next = middle.addingTimeInterval(skew + 1)
                            let shifted = value.timing(at: next, continuous: current + 1)
                            precondition(shifted.remaining <= max(0, reading.remaining - 1))
                            _ = value.refreshClockAnchor(at: next, continuous: current + 1)
                            let corrected = value.timing(at: middle.addingTimeInterval(2), continuous: current + 2)
                            precondition(corrected.remaining <= shifted.remaining)
                            precondition(value.timing(at: end, continuous: 1).isExpired)
                            precondition(value.timing(at: end, continuous: current + 3).isExpired)
                            precondition(value.timing(at: end, continuous: nil).isExpired)
                            changes += 1
                        }
                    }
                }
                var legacy = ZenSession(id: id, startTime: start, endTime: end,
                                        allowedApplications: ["Maps"], continuousStart: nil)
                precondition(legacy.timing(at: end, continuous: nil).isExpired)
                _ = legacy.refreshClockAnchor(at: start.addingTimeInterval(2), continuous: 900)
                precondition(legacy.timing(at: start.addingTimeInterval(-1), continuous: 900).remaining == seconds - 2)
            }
        }
        print("PASS \(windows) windows, \(changes) clock sequences, 468 additional year windows, \(TimeZone.current.identifier)")
    }
}
