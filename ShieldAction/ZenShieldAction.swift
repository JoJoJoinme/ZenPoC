import Foundation
import ManagedSettings
import OSLog

final class ZenShieldAction: ShieldActionDelegate {
    private let logger = Logger(subsystem: "ZenPoC", category: "ShieldAction")

    override func handle(action: ShieldAction, for application: ApplicationToken,
                         completionHandler: @escaping (ShieldActionResponse) -> Void) {
        checkDeadline(completionHandler)
    }

    override func handle(action: ShieldAction, for category: ActivityCategoryToken,
                         completionHandler: @escaping (ShieldActionResponse) -> Void) {
        checkDeadline(completionHandler)
    }

    override func handle(action: ShieldAction, for webDomain: WebDomainToken,
                         completionHandler: @escaping (ShieldActionResponse) -> Void) {
        checkDeadline(completionHandler)
    }

    private func checkDeadline(_ complete: (ShieldActionResponse) -> Void) {
        do {
            _ = try ZenEngine.reconcileFromShield()
        } catch {
            logger.error("Deadline check failed: \(error.localizedDescription, privacy: .public)")
        }
        // Close the shielded app. On its next launch iOS evaluates all restrictions again.
        complete(.close)
    }
}
