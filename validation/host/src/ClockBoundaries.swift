import Foundation
import ManagedSettings

@main
struct ClockBoundaries {
    static func main() throws {
        let utc = TimeZone(secondsFromGMT: 0)!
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
                    for date in [window.start, window.end] {
                        let components = ZenPolicy.scheduleComponents(for: date)
                        precondition(components.timeZone == utc && components.date == date)
                    }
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
        print("PASS \(windows) windows, \(changes) clock sequences, \(TimeZone.current.identifier)")
    }
}
