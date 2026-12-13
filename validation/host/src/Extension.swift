import AuditIO
import DeviceActivity
import Foundation
import ManagedSettings

@main
struct Driver {
  static func main() {
    let operation = CommandLine.arguments[1]
    let storedName = DeviceActivityCenter().activities.first {
      $0.rawValue.contains("recovery.") == operation.hasPrefix("backup")
    }
    switch operation {
    case "primary-end", "backup-end":
      ZenMonitor().intervalDidEnd(for: storedName!)
    case "primary-start", "backup-start":
      ZenMonitor().intervalDidStart(for: storedName!)
    case "primary-will-end", "backup-will-end":
      ZenMonitor().intervalWillEndWarning(for: storedName!)
    case "backup-will-start", "primary-will-start":
      ZenMonitor().intervalWillStartWarning(for: storedName!)
    case "category", "web-domain":
      let action = ZenShieldAction()
      let complete: (ShieldActionResponse) -> Void = { print("response=\($0)") }
      if operation == "category" {
        action.handle(action: .primaryButtonPressed, for: ActivityCategoryToken(), completionHandler: complete)
      } else {
        action.handle(action: .primaryButtonPressed, for: WebDomainToken(), completionHandler: complete)
      }
    case "shield-button":
      let action = ZenShieldAction()
      action.handle(action: .primaryButtonPressed, for: "restricted") { value in
        print("response=\(value)")
      }
    default: fatalError("Unexpected callback")
    }
  }
}
