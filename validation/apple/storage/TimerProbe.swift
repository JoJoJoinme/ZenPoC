// Negative control on a new CoreSimulator device without Screen Time consent.
// No events, activity tokens, policy, shield, auth request or user data.
#if targetEnvironment(simulator)
import SwiftUI
import Foundation
import FamilyControls
import DeviceActivity

@main
struct TimerProbe: App {
    var body: some Scene { WindowGroup { Probe() } }
}

private struct Probe: View {
    @State private var ran = false
    @State private var text = "Testing empty simulator timers"

    var body: some View {
        Text(text).task {
            guard !ran else { return }
            ran = true
            do { try await measure() }
            catch { text = error.localizedDescription }
        }
    }

    @MainActor
    func measure() async throws {
        guard let uuid = ProcessInfo.processInfo.environment["ZEN_TIMER_ID"], let id = UUID(uuidString: uuid),
              let step = ProcessInfo.processInfo.environment["ZEN_TIMER_ACTION"],
              ["register", "inspect", "stop"].contains(step),
              let group = Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String,
              let base = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else {
            throw ZenError("Simulator work item unavailable")
        }
        let auth = AuthorizationCenter.shared
        guard auth.authorizationStatus == .notDetermined else {
            throw ZenError("Run this experiment only on a fresh simulator without authorization.")
        }
        let documents = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                                    appropriateFor: nil, create: true)
        let report = documents.appendingPathComponent("zen-timer-\(step)-\(uuid).json")
        let center = DeviceActivityCenter()
        let start = Date()
        var result: [String: Any] = [
            "os": ProcessInfo.processInfo.operatingSystemVersionString, "pid": ProcessInfo.processInfo.processIdentifier,
            "started": start.timeIntervalSince1970, "step": step, "id": uuid,
            "authorizationBefore": String(describing: auth.authorizationStatus)
        ]
        func write(_ stage: String) throws {
            result["stage"] = stage
            result["time"] = Date().timeIntervalSince1970
            try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
                .write(to: report, options: .atomic)
            text = stage
        }
        let names: [DeviceActivityName] = ["primary", "recovery"].map { DeviceActivityName("clock." + uuid + "." + $0) }
        func visible() -> [String] {
            let registered = Set(center.activities)
            return names.filter { registered.contains($0) }.map(\.rawValue)
        }
        try write("checkingRegistry")
        result["initial"] = visible()
        if step == "register" {
            let end = ZenPolicy.deadline(start: start, duration: 300)
            let sample = ZenSession(id: id, startTime: start, endTime: end, allowedApplications: [])
            let windows = DeviceActivityScheduler.windows(for: sample)
            result["deadline"] = end.timeIntervalSince1970
            var attempts = [[String: Any]]()
            for (name, range) in zip(names, [windows.primary, windows.recovery]) {
                let schedule = DeviceActivityScheduler.makeSchedule(range)
                var trial: [String: Any] = [
                    "name": name.rawValue, "start": range.start.timeIntervalSince1970,
                    "end": range.end.timeIntervalSince1970, "eventCount": 0,
                    "datesMatch": DeviceActivityScheduler.matches(schedule.nextInterval, window: range)
                ]
                try write("requestingEmptyTimer")
                let before = Date()
                do {
                    try center.startMonitoring(name, during: schedule, events: [:])
                    trial["returned"] = true
                } catch {
                    trial["returned"] = false
                    trial["errorCode"] = (error as NSError).code
                    trial["errorDomain"] = (error as NSError).domain
                    trial["reason"] = error.localizedDescription
                    trial["error"] = String(describing: error)
                }
                trial["elapsed"] = Date().timeIntervalSince(before)
                attempts.append(trial)
                result["attempts"] = attempts
                try write("timerCallFinished")
            }
            try await Task.sleep(nanoseconds: 1_000_000_000)
        }
        let traces = try FileManager.default.contentsOfDirectory(at: base, includingPropertiesForKeys: nil)
            .filter { $0.lastPathComponent.hasPrefix("timer-\(uuid)-") && $0.pathExtension == "json" }
        result["events"] = try traces.map { try JSONSerialization.jsonObject(with: Data(contentsOf: $0)) }
        if step == "stop" {
            try write("stopping")
            center.stopMonitoring(names)
            try await Task.sleep(nanoseconds: 1_000_000_000)
        }
        result["final"] = visible()
        result["authorizationAfter"] = String(describing: auth.authorizationStatus)
        try write("observed")
    }
}
#else
#error("Simulator only")
#endif
