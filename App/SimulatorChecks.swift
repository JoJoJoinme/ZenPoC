#if targetEnvironment(simulator)
import DeviceActivity
import Foundation

private struct IntervalObservation: Encodable {
    let kind: String
    let startUTCSeconds: Double
    let endUTCSeconds: Double
    let warningSeconds: Int?
    let returnedStartUTCSeconds: Double?
    let returnedEndUTCSeconds: Double?
    let matches: Bool

    init(kind: String, window: DateInterval) {
        self.kind = kind
        let schedule = DeviceActivityScheduler.makeSchedule(window)
        let result = schedule.nextInterval
        warningSeconds = schedule.warningTime?.second
        startUTCSeconds = window.start.timeIntervalSince1970
        endUTCSeconds = window.end.timeIntervalSince1970
        returnedStartUTCSeconds = result?.start.timeIntervalSince1970
        returnedEndUTCSeconds = result?.end.timeIntervalSince1970
        matches = DeviceActivityScheduler.matches(result, window: window)
    }
}

private struct Trial: Encodable {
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

// Invoked only by an explicit simulator launch argument. No registration,
// authorization request or restriction is issued during this calculation.
enum SimulatorChecks {
    private struct Report: Encodable {
        let pid: Int32
        let trials: [Trial]
    }

    static func recordWindowsIfRequested() {
        guard CommandLine.arguments.contains("--check-intervals") else { return }
        do {
            let documents = try FileManager.default.url(
                for: .documentDirectory, in: .userDomainMask, appropriateFor: nil, create: true
            )
            let report = Report(
                pid: ProcessInfo.processInfo.processIdentifier,
                trials: [300.0, 960, 1800, 3600, 5400, 7200].map { Trial(duration: $0) }
            )
            try JSONEncoder().encode(report).write(
                to: documents.appendingPathComponent("zen-intervals.json"), options: .atomic
            )
        } catch {
            print("Could not record schedule evidence: \(error.localizedDescription)")
        }
    }
}
#endif
