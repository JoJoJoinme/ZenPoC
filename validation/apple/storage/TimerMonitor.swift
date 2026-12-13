// A temporary extension that records only timer boundaries for this empty test.
// No session engine, restrictions, external calls or usage events.
#if targetEnvironment(simulator)
import Foundation
import DeviceActivity

final class ZenMonitor: DeviceActivityMonitor {
    private func record(_ event: String, _ name: DeviceActivityName) {
        let parts = name.rawValue.components(separatedBy: ".")
        guard parts.count == 3, parts[0] == "clock", UUID(uuidString: parts[1]) != nil,
              ["primary", "recovery"].contains(parts[2]),
              let group = Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String,
              let base = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else { return }
        let item: [String: Any] = [
            "name": name.rawValue, "time": Date().timeIntervalSince1970, "event": event,
            "pid": ProcessInfo.processInfo.processIdentifier
        ]
        let file = base.appendingPathComponent("timer-\(parts[1])-\(UUID().uuidString).json")
        try? JSONSerialization.data(withJSONObject: item).write(to: file, options: .atomic)
    }

    override func intervalDidStart(for activity: DeviceActivityName) {
        super.intervalDidStart(for: activity)
        record("start", activity)
    }

    override func intervalDidEnd(for activity: DeviceActivityName) {
        super.intervalDidEnd(for: activity)
        record("end", activity)
    }

    override func intervalWillStartWarning(for activity: DeviceActivityName) {
        super.intervalWillStartWarning(for: activity)
        record("willStart", activity)
    }

    override func intervalWillEndWarning(for activity: DeviceActivityName) {
        super.intervalWillEndWarning(for: activity)
        record("willEnd", activity)
    }
}
#else
#error("Simulator only")
#endif
