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
            let state = try ZenEngine.reconcileFromShield()
            if state.phase != .recovering {
                // On next launch iOS evaluates all restrictions again.
                complete(.close)
                return
            }
        } catch {
            logger.error("Deadline check failed: \(error.localizedDescription, privacy: .private)")
        }
        // Ask iOS to open the host for foreground recovery after a timeout.
        #if compiler(>=6.3) || os(Linux)
        if #available(iOS 26.5, *) {
            complete(.openParentalControlsApp)
            return
        }
        #endif
        complete(.defer)
    }
}
