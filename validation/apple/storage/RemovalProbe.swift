// Only built in a separately created disposable simulator. No sessions,
// tokens, shield or authorization requests. No device credentials.
#if targetEnvironment(simulator)
import FamilyControls
import Foundation
import ManagedSettings
import SwiftUI

@main
struct RemovalProbe: App {
    var body: some Scene { WindowGroup { Panel() } }
}

private struct Panel: View {
    @State private var result = "Pending"

    var body: some View {
        Text(result).accessibilityIdentifier("probeStatus").task {
            guard result == "Pending" else { return }
            result = "Observing"
            do { try await measure() }
            catch { result = "Stopped " + error.localizedDescription }
        }
    }

    @MainActor
    private func measure() async throws {
        let env = ProcessInfo.processInfo.environment
        let trial = "__TRIAL__"
        guard let action = env["ZEN_MENU_STEP"], ["baseline", "request", "reopen", "clear"].contains(action),
              env["SIMULATOR_DEVICE_NAME"] == "ZenMenu-" + trial,
              AuthorizationCenter.shared.authorizationStatus == .notDetermined else {
            throw ZenError("Only a new, unapproved simulator is supported.")
        }
        let dir = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                              appropriateFor: nil, create: true)
        let file = dir.appendingPathComponent("menu-" + trial + "-" + action + ".json")
        let store = ManagedSettingsStore(named: .init("lab.removal." + trial))
        let previous = dir.appendingPathComponent("menu-" + trial + "-request.json")
        func sample() -> String {
            let bits = [store.application.denyAppRemoval, store.dateAndTime.requireAutomaticDateAndTime]
            return bits.map { $0 == nil ? "-" : $0 == true ? "1" : "0" }.joined()
        }
        let before = sample()
        let marker = FileManager.default.fileExists(atPath: previous.path)
        switch action {
        case "request":
            guard !marker && before == "--" else { throw ZenError("Unexpected initial store.") }
            store.application.denyAppRemoval = true
            store.dateAndTime.requireAutomaticDateAndTime = true
        case "clear":
            store.clearAllSettings()
        default:
            break
        }
        try await Task.sleep(nanoseconds: 2_000_000_000)
        let after = sample()
        let observation: [String: Any] = [
            "action": action, "trial": trial, "before": before, "after": after, "marker": marker,
            "authorization": String(describing: AuthorizationCenter.shared.authorizationStatus),
            "time": Date().timeIntervalSince1970, "pid": ProcessInfo.processInfo.processIdentifier,
            "os": ProcessInfo.processInfo.operatingSystemVersionString
        ]
        try JSONSerialization.data(withJSONObject: observation, options: [.sortedKeys]).write(to: file, options: .atomic)
        result = "Recorded " + action + " " + before + " " + after + (marker ? " retained" : " new")
    }
}
#else
#error("Use a new disposable simulator")
#endif
