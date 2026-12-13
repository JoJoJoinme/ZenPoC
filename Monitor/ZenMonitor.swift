import DeviceActivity
import Foundation
import OSLog

final class ZenMonitor: DeviceActivityMonitor {
    private let logger = Logger(subsystem: Bundle.main.bundleIdentifier ?? "ZenMonitor", category: "monitor")

    override func intervalDidStart(for activity: DeviceActivityName) {
        super.intervalDidStart(for: activity)
        logCallback(activity, event: "start") {
            _ = try ZenEngine.monitorStarted(activity)
        }
    }

    override func intervalDidEnd(for activity: DeviceActivityName) {
        super.intervalDidEnd(for: activity)
        logCallback(activity, event: "end") {
            _ = try ZenEngine.monitorEnded(activity)
        }
    }

    override func intervalWillStartWarning(for activity: DeviceActivityName) {
        super.intervalWillStartWarning(for: activity)
        logCallback(activity, event: "willStart") {
            _ = try ZenEngine.monitorWarning(activity, starting: true)
        }
    }

    override func intervalWillEndWarning(for activity: DeviceActivityName) {
        super.intervalWillEndWarning(for: activity)
        logCallback(activity, event: "willEnd") {
            _ = try ZenEngine.monitorWarning(activity, starting: false)
        }
    }

    private func logCallback(_ activity: DeviceActivityName, event: String, reconcile: () throws -> Void) {
        let source = "monitor.\(event).\(activity.rawValue)"
        logger.notice("Received \(source, privacy: .private)")
        do {
            try reconcile()
        } catch {
            logger.error("Failed to reconcile \(source, privacy: .private): \(error.localizedDescription, privacy: .private)")
        }
    }
}
