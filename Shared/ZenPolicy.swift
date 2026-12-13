import Foundation
#if os(Linux)
import Glibc
#else
import Darwin
#endif

enum ZenPolicy {
    // nil removes the category policy. An empty set actively shields all
    // shieldable apps. Each session must allow an app for it to pass.
    static func allowedApplications<Token: Hashable>(_ allowlists: [Set<Token>]) -> Set<Token>? {
        guard var allowed = allowlists.first else { return nil }
        for allowlist in allowlists.dropFirst() {
            allowed.formIntersection(allowlist)
        }
        return allowed
    }

    // Both clocks advance during device sleep. Their readings are meaningful
    // across processes in a boot, but are not a stable identifier for a boot.
    static func continuousTime() -> TimeInterval? {
        #if os(Linux)
        var value = timespec()
        guard clock_gettime(CLOCK_BOOTTIME, &value) == 0 else { return nil }
        return Double(value.tv_sec) + Double(value.tv_nsec) / 1_000_000_000
        #else
        return Double(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)) / 1_000_000_000
        #endif
    }

    static func deadline(start: Date, duration: TimeInterval) -> Date {
        Date(timeIntervalSince1970: ceil(start.timeIntervalSince1970 + duration))
    }

    static func scheduleComponents(for window: DateInterval) -> (start: DateComponents, end: DateComponents) {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        // On iOS 27.2, nextInterval can turn Dec 31 into Jan 1 of the
        // same year if the endpoints have different years. Zen windows
        // are at most 2h + rounding, so a fixed UTC+6 representation puts
        // both on Jan 1. Never shift the requested instants or the deadline.
        if !calendar.isDate(window.start, equalTo: window.end, toGranularity: .year) {
            calendar.timeZone = TimeZone(secondsFromGMT: 6 * 3600)!
        }
        let fields: Set<Calendar.Component> = [.calendar, .timeZone, .year, .month, .day, .hour, .minute, .second]
        return (calendar.dateComponents(fields, from: window.start),
                calendar.dateComponents(fields, from: window.end))
    }

    static func monitorStart(start: Date, end: Date) -> Date {
        min(start, end.addingTimeInterval(-16 * 60))
    }
}
