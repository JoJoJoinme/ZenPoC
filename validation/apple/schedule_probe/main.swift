import DeviceActivity
import Foundation

struct IntervalObservation: Encodable {
    let kind: String
    let startUTCSeconds: Double
    let endUTCSeconds: Double
    let returnedStartUTCSeconds: Double?
    let returnedEndUTCSeconds: Double?
    let matches: Bool

    init(kind: String, window: DateInterval) {
        self.kind = kind
        let result = DeviceActivityScheduler.makeSchedule(window).nextInterval
        startUTCSeconds = window.start.timeIntervalSince1970
        endUTCSeconds = window.end.timeIntervalSince1970
        returnedStartUTCSeconds = result?.start.timeIntervalSince1970
        returnedEndUTCSeconds = result?.end.timeIntervalSince1970
        matches = DeviceActivityScheduler.matches(result, window: window)
    }
}

struct Trial: Encodable {
    let durationSeconds: Double
    let clickUTCSeconds: Double
    let deadlineUTCSeconds: Double
    let windows: [IntervalObservation]

    init(duration: TimeInterval) {
        let now = Date()
        let end = ZenPolicy.deadline(start: now, duration: duration)
        let session = ZenSession(id: UUID(), startTime: now, endTime: end, allowedApplications: [])
        let intervals = DeviceActivityScheduler.windows(for: session)
        durationSeconds = duration
        clickUTCSeconds = now.timeIntervalSince1970
        deadlineUTCSeconds = end.timeIntervalSince1970
        windows = [IntervalObservation(kind: "primary", window: intervals.primary),
                   IntervalObservation(kind: "recovery", window: intervals.recovery)]
    }
}

// Calculate every window independently. Only the app calls startMonitoring.
let results = [300.0, 960, 1800, 3600, 5400, 7200].map { Trial(duration: $0) }
let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
FileHandle.standardOutput.write(try encoder.encode(results))
