// This negative control runs only on an empty, disposable CoreSimulator.
// No tokens, shields, app usage, passcodes, authorization or identity changes.
// Clear both test requests before testing a simulator uninstall.
#if targetEnvironment(simulator)
import SwiftUI
import Foundation
import FamilyControls
import ManagedSettings

@main
struct ReadbackProbe: App {
    var body: some Scene { WindowGroup { Controls() } }
}

private struct Controls: View {
    @State private var ran = false
    @State private var status = "Waiting for this isolated control"

    var body: some View {
        Text(status).task {
            guard !ran else { return }
            ran = true
            do { try await sample() }
            catch { status = error.localizedDescription }
        }
    }

    @MainActor
    private func sample() async throws {
        let environment = ProcessInfo.processInfo.environment
        guard let nonce = environment["ZEN_FIXTURE_ID"], UUID(uuidString: nonce) != nil,
              let stage = environment["ZEN_FIXTURE_STEP"], ["measure", "restart", "reinstall"].contains(stage),
              let device = environment["SIMULATOR_DEVICE_NAME"], device == "ZenReadback-" + nonce.prefix(8),
              let group = Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String,
              let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group),
              AuthorizationCenter.shared.authorizationStatus == .notDetermined else {
            throw ZenError("Requires a new, unapproved test simulator.")
        }
        let documents = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
        let path = documents.appendingPathComponent("zen-fresh-" + nonce + "-" + stage + ".json")
        let flag = folder.appendingPathComponent("zen-deletion-marker.txt")
        let name = "lab." + nonce.prefix(12)
        var result: [String: Any] = [
            "id": nonce, "step": stage, "pid": ProcessInfo.processInfo.processIdentifier,
            "os": ProcessInfo.processInfo.operatingSystemVersionString,
            "initialStatus": String(describing: AuthorizationCenter.shared.authorizationStatus),
            "markerAtLaunch": FileManager.default.fileExists(atPath: flag.path),
            "markerMatches": (try? String(contentsOf: flag, encoding: .utf8)) == nonce
        ]
        func write(_ key: String) throws {
            result["stage"] = key
            result["finalStatus"] = String(describing: AuthorizationCenter.shared.authorizationStatus)
            try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys]).write(to: path, options: .atomic)
            status = key
        }
        func read(_ store: ManagedSettingsStore) -> [String: String] {
            var values = [
                "denyAppRemoval": store.application.denyAppRemoval.map { String($0) } ?? "unset",
                "requireAutomaticDateAndTime": store.dateAndTime.requireAutomaticDateAndTime.map { String($0) } ?? "unset"
            ]
            if #available(iOS 26.5, *) { values["isActive"] = String(store.isActive) }
            return values
        }

        try write("observing")
        let store = ManagedSettingsStore(named: .init(String(name)))
        result["before"] = read(store)
        guard stage == "measure" else {
            try write("finished")
            return
        }
        guard !FileManager.default.fileExists(atPath: flag.path),
              store.application.denyAppRemoval == nil, store.dateAndTime.requireAutomaticDateAndTime == nil else {
            throw ZenError("Expected an empty new simulator and a new test store.")
        }
        try nonce.write(to: flag, atomically: true, encoding: .utf8)
        try write("baseline")
        do {
            defer { store.clearAllSettings() }
            store.application.denyAppRemoval = true
            store.dateAndTime.requireAutomaticDateAndTime = true
            result["immediate"] = read(store)
            try write("readBack")
            try await Task.sleep(nanoseconds: 1_500_000_000)
            result["sameInstance"] = read(store)
            result["anotherInstance"] = read(ManagedSettingsStore(named: .init(String(name))))
        }
        try await Task.sleep(nanoseconds: 1_000_000_000)
        result["cleared"] = read(ManagedSettingsStore(named: .init(String(name))))
        try write("finished")
    }
}
#else
#error("Disposable simulator experiment only")
#endif
