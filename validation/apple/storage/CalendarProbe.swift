// Temporary simulator entry. Reads nextInterval only, never registers a wake.
#if targetEnvironment(simulator)
import DeviceActivity
import Foundation
import SwiftUI

@main
struct CalendarProbe: App {
    var body: some Scene { WindowGroup { Study() } }
}

private struct Study: View {
    @State private var started = false

    var body: some View {
        Text("Zen schedule boundaries").task {
            guard !started else { return }
            started = true
            do {
                let nonce = ProcessInfo.processInfo.environment["ZEN_DATES_ID"] ?? ""
                guard UUID(uuidString: nonce) != nil else { return }
                let report = try await Task.detached { try Study.generate(nonce) }.value
                let documents = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                                            appropriateFor: nil, create: true)
                try report.write(to: documents.appendingPathComponent("zen-dates-\(nonce).json"), options: .atomic)
            } catch { print("Could not record simulator dates: \(error)") }
        }
    }

    private nonisolated static func candidate(_ window: DateInterval, _ seconds: Int) -> DeviceActivitySchedule {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: seconds)!
        let fields: Set<Calendar.Component> = [.calendar, .timeZone, .year, .month, .day, .hour, .minute, .second]
        return DeviceActivitySchedule(intervalStart: calendar.dateComponents(fields, from: window.start),
                                      intervalEnd: calendar.dateComponents(fields, from: window.end),
                                      repeats: false, warningTime: DateComponents(second: 30))
    }

    private nonisolated static func generate(_ nonce: String) throws -> Data {
        let now = Date()
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = TimeZone(secondsFromGMT: 0)!
        let after = now.addingTimeInterval(2 * 86400)
        let nextYear = utc.component(.year, from: after) + 1
        var instants = [(String, Date)]()
        for month in 1...12 {
            for day in [1, 16] {
                let date = utc.date(from: DateComponents(year: nextYear, month: month, day: day))!
                instants.append(("month-\(month)-day-\(day)", date))
            }
        }
        let leap = utc.nextDate(after: after, matching: DateComponents(month: 2, day: 29, hour: 0), matchingPolicy: .strict)!
        instants.append(("leap", leap))
        instants.append(("leap-end", leap.addingTimeInterval(86400)))
        instants.append(("second-year", utc.date(from: DateComponents(year: nextYear + 1, month: 1, day: 1))!))
        var rows: [[String: Any]] = []
        for (label, center) in instants {
            for seconds in [300.0, 960, 1800, 3600, 5400, 7200] {
                for crossing in ["primary", "backup"] {
                    let offset = (crossing == "primary" ? -seconds / 2 : -seconds - 525) + 0.25
                    let start = center.addingTimeInterval(offset)
                    let session = ZenSession(id: UUID(), startTime: start,
                                             endTime: ZenPolicy.deadline(start: start, duration: seconds),
                                             allowedApplications: [])
                    let windows = DeviceActivityScheduler.windows(for: session)
                    let window = crossing == "primary" ? windows.primary : windows.recovery
                    var checks: [[String: Any]] = []
                    for variant in ["production", "utc", "west6", "east6", "east8"] {
                        let zone = ["utc": 0, "west6": -6, "east6": 6, "east8": 8][variant]
                        let schedule = zone.map { candidate(window, $0 * 3600) } ?? DeviceActivityScheduler.makeSchedule(window)
                        let result = schedule.nextInterval
                        checks.append(["method": variant, "matched": DeviceActivityScheduler.matches(result, window: window),
                                       "start": result?.start.timeIntervalSince1970 ?? -1,
                                       "end": result?.end.timeIntervalSince1970 ?? -1,
                                       "warning": schedule.warningTime?.second ?? -1])
                    }
                    rows.append(["day": label, "seconds": seconds, "window": crossing,
                                 "start": window.start.timeIntervalSince1970, "end": window.end.timeIntervalSince1970,
                                 "checks": checks])
                }
            }
        }
        let record: [String: Any] = ["nonce": nonce, "pid": ProcessInfo.processInfo.processIdentifier,
                                    "os": ProcessInfo.processInfo.operatingSystemVersionString,
                                    "zone": TimeZone.current.identifier, "time": now.timeIntervalSince1970, "rows": rows]
        return try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
    }
}
#else
#error("Run the date diagnostic on a disposable simulator only")
#endif
