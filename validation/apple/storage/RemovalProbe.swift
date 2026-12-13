// Only built in a separately created disposable simulator. No sessions,
// tokens or authorization requests. Only the explicit category probe requests
// an empty-exception category shield. No device credentials.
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
        let mode = Bundle.main.object(forInfoDictionaryKey: "ZenMeasurementMode") as? String
        var groupMarker = false
        if let mode {
            let expected = "dev.zenpoc.discard.x" + trial
            guard ["direct", "model", "category"].contains(mode), Bundle.main.bundleIdentifier == expected,
                  let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: "group." + expected)
            else { throw ZenError("Temporary test group unavailable") }
            let mark = folder.appendingPathComponent("zen-temporary-test.txt")
            groupMarker = FileManager.default.fileExists(atPath: mark.path)
            if action == "request" {
                guard !groupMarker else { throw ZenError("Not a fresh install") }
                try trial.write(to: mark, atomically: true, encoding: .utf8)
                guard (try String(contentsOf: mark, encoding: .utf8)) == trial else { throw ZenError("Missing marker") }
            }
        }
        let hasShield = mode == "category"
        let storeName = (mode == "model" || hasShield) ? "zen.sessions" : "lab.removal." + trial
        let store = ManagedSettingsStore(named: .init(storeName))
        var checks: [String: Any] = [:]
        let previous = dir.appendingPathComponent("menu-" + trial + "-request.json")
        func sample() -> String {
            let bits = [store.application.denyAppRemoval, store.dateAndTime.requireAutomaticDateAndTime]
            return bits.map { $0 == nil ? "-" : $0 == true ? "1" : "0" }.joined()
        }
        func category() -> String {
            switch store.shield.applicationCategories {
            case nil: return "unset"
            case .all(let allowed)?: return allowed.isEmpty ? "all" : "unexpectedExceptions"
            default: return "other"
            }
        }
        let before = sample()
        let priorCategory = category()
        let marker = FileManager.default.fileExists(atPath: previous.path)
        switch action {
        case "request":
            guard !marker && before == "--" else { throw ZenError("Unexpected initial store.") }
            guard priorCategory == "unset" else { throw ZenError("Preexisting shield") }
            store.application.denyAppRemoval = true
            store.dateAndTime.requireAutomaticDateAndTime = true
            if hasShield {
                // No picker tokens. This group and bundle exist only in this simulator.
                store.shield.applicationCategories = .all(except: [])
            }
        case "clear" where mode == "model" || hasShield:
            // No direct cleanup here. Let the app's regular foreground read
            // detect a stale request in the absence of a live session.
            let initial = try ZenEngine.snapshot()
            guard initial.sessions.isEmpty && initial.pending.isEmpty && initial.interrupted == nil
            else { throw ZenError("Unexpected ledger on the new installation") }
            checks["empty"] = true
            checks["before"] = initial.phase.rawValue
            let model = SessionModel()
            await model.read(foregroundEntry: true, revoked: false)
            checks["after"] = model.snapshot?.phase.rawValue ?? "noSnapshot"
            checks["ready"] = model.snapshot?.isReady == true && model.readError == nil
            if #available(iOS 26.5, *) { checks["activeAfter"] = store.isActive }
        case "clear":
            store.clearAllSettings()
        default:
            break
        }
        try await Task.sleep(nanoseconds: 2_000_000_000)
        let after = sample()
        let afterCategory = category()
        let observation: [String: Any] = [
            "categoryBefore": priorCategory, "categoryAfter": afterCategory,
            "action": action, "trial": trial, "before": before, "after": after, "marker": marker,
            "model": checks, "groupMarkerAtLaunch": groupMarker,
            "authorization": String(describing: AuthorizationCenter.shared.authorizationStatus),
            "time": Date().timeIntervalSince1970, "pid": ProcessInfo.processInfo.processIdentifier,
            "os": ProcessInfo.processInfo.operatingSystemVersionString
        ]
        try JSONSerialization.data(withJSONObject: observation, options: [.sortedKeys]).write(to: file, options: .atomic)
        result = "Recorded " + action + " " + before + " " + after + (marker ? " retained" : " new")
        if hasShield { result += " category=" + afterCategory }
    }
}
#else
#error("Use a new disposable simulator")
#endif
