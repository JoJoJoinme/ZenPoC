// Two lab apps only. The compiler binds all three Screen Time imports to
// test doubles. No real Screen Time entitlement, tokens, or device settings.
#if targetEnvironment(simulator) && ZEN_LAB
import SwiftUI
import Foundation
import AuditIO
import ManagedSettings
import DeviceActivity
#if !ZEN_MONITOR
import FamilyControls
#endif

@main
struct Lab: App {
    var body: some Scene { WindowGroup { ReportView() } }
}

struct ReportView: View {
    @State private var started = false
    @State private var progress = "Opening shared folder"

    var body: some View {
        VStack(spacing: 10) {
            Text("Zen simulator lab").font(.headline)
            Text("Simulated settings. No restrictions.")
            Text(progress)
        }
        .task {
            guard !started else { return }
            started = true
            let env = ProcessInfo.processInfo.environment
            guard let task = env["ZEN_LAB_STEP"], let nonce = env["ZEN_LAB_ID"],
                  UUID(uuidString: nonce) != nil else { return }
            var record: [String: Any] = ["step": task, "nonce": nonce,
                "pid": ProcessInfo.processInfo.processIdentifier, "os": ProcessInfo.processInfo.operatingSystemVersionString,
                "bundle": Bundle.main.bundleIdentifier ?? "", "started": Date().timeIntervalSince1970,
                "uptime": ProcessInfo.processInfo.systemUptime, "simulatedSettings": true]
            do {
                let values = try await run(task)
                record.merge(values) { _, rhs in rhs }
                record["ok"] = true
                progress = task + " finished"
            } catch {
                record["ok"] = false
                record["error"] = error.localizedDescription
                progress = "Stopped " + error.localizedDescription
            }
            record["finished"] = Date().timeIntervalSince1970
            do {
                let directory = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                                             appropriateFor: nil, create: true)
                try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
                    .write(to: directory.appendingPathComponent("zen-lab-\(nonce).json"), options: .atomic)
            } catch { progress = error.localizedDescription }
        }
    }

    @MainActor private func run(_ step: String) async throws -> [String: Any] {
        var result: [String: Any] = [:]
        let mark = "ZenLabControl"
        let previous = try ZenEngine.snapshot()
        result["before"] = previous.phase.rawValue
        #if ZEN_MONITOR
        guard AuditIO.get(String.self, "witness.json") == mark else {
            throw ZenError("Two simulator apps did not see the same test group.")
        }
        switch step {
        case "warm-reader", "before-deadline", "verify-release": break
        case "inject-primary", "inject-warning", "inject-backup":
            guard let session = previous.sessions.first, session.timing().isExpired else {
                throw ZenError("Refusing to inject an expiry before the local clock expires.")
            }
            let monitor = ZenMonitor()
            let id = session.id
            switch step {
            case "inject-primary": monitor.intervalDidEnd(for: DeviceActivityScheduler.name(id))
            case "inject-warning": monitor.intervalWillStartWarning(for: DeviceActivityScheduler.recoveryName(id))
            default: monitor.intervalDidStart(for: DeviceActivityScheduler.recoveryName(id))
            }
        default: throw ZenError("Invalid monitor step.")
        }
        #else
        switch step {
        case "warm-writer":
            guard previous.isReady, AuditIO.get(Bool.self, "used.json") == nil else {
                throw ZenError("Expected an unused lab sandbox.")
            }
            AuditIO.put(mark, "witness.json")
            AuditIO.put(true, "used.json")
        case "begin":
            guard previous.isReady, AuditIO.get(String.self, "witness.json") == mark else {
                throw ZenError("Expected an empty lab session.")
            }
            AuthorizationCenter.shared.scenarioStatus = .approved
            let model = SessionModel()
            try await model.start(seconds: 300, exceptions: ["First", "Second"], strict: true)
        default: throw ZenError("Invalid host step.")
        }
        #endif
        let observed = try ZenEngine.snapshot()
        result["phase"] = observed.phase.rawValue
        result["sessions"] = observed.sessions.count
        result["registered"] = DeviceActivityCenter().activities.count
        if let active = observed.sessions.first {
            result["deadline"] = active.endTime.timeIntervalSince1970
            result["start"] = active.startTime.timeIntervalSince1970
            result["remaining"] = active.timing().remaining
            result["basis"] = active.timing().basis
        }
        let store = ManagedSettingsStore(named: .init("zen.sessions"))
        result["denyRemoval"] = store.application.denyAppRemoval == true
        result["automaticTime"] = store.dateAndTime.requireAutomaticDateAndTime == true
        if case .all(let allowed)? = store.shield.applicationCategories {
            result["shield"] = "allExcept"
            result["allow"] = allowed.map(\.value).sorted()
        } else {
            result["shield"] = "none"
        }
        let url = AuditIO.url("sessions-v1.json")
        if FileManager.default.fileExists(atPath: url.path) {
            result["excludedFromBackup"] = try url.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true
        }
        return result
    }
}
#else
#error("Run only in the isolated simulator experiment")
#endif
