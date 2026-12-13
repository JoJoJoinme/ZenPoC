import AuditIO
import Foundation

// Synthetic identifiers. No real tokens, app inventory or Apple credentials.
public typealias ApplicationToken = String
public struct ActivityCategoryToken {}
public struct WebDomainToken {}
public enum ShieldAction { case primaryButtonPressed }
public enum ShieldActionResponse { case close, `defer`, openParentalControlsApp }
open class ShieldActionDelegate {
  public init() {}
  open func handle(
    action: ShieldAction, for application: ApplicationToken,
    completionHandler: @escaping (ShieldActionResponse) -> Void
  ) {}
  open func handle(
    action: ShieldAction, for category: ActivityCategoryToken,
    completionHandler: @escaping (ShieldActionResponse) -> Void
  ) {}
  open func handle(
    action: ShieldAction, for webDomain: WebDomainToken,
    completionHandler: @escaping (ShieldActionResponse) -> Void
  ) {}
}
public enum CategoryPolicy: Equatable, Codable {
  case all(except: Set<ApplicationToken>)
  case unexpected
}
public final class ShieldSettings {
  public var applicationCategories: CategoryPolicy? {
    get { AuditIO.get(CategoryPolicy.self, "shield.json") }
    set {
      if ProcessInfo.processInfo.environment["ZEN_REVIEW_IGNORE_CLEAR"] == "1", newValue == nil {
        return
      }
      if ProcessInfo.processInfo.environment["ZEN_REVIEW_IGNORE_SET"] == "1", newValue != nil {
        return
      }
      if let newValue {
        AuditIO.put(newValue, "shield.json")
      } else if FileManager.default.fileExists(atPath: AuditIO.url("shield.json").path) {
        try! FileManager.default.removeItem(at: AuditIO.url("shield.json"))
      }
    }
  }
}
public final class ManagedSettingsStore {
  public struct Name {
    public init(_ name: String) { precondition(name == "zen.sessions") }
  }
  public var isActive: Bool {
    get { AuditIO.get(Bool.self, "active.json") ?? true }
    set {
      if ProcessInfo.processInfo.environment["ZEN_REVIEW_DISABLE"] == nil {
        AuditIO.put(newValue, "active.json")
      }
    }
  }
  public let shield = ShieldSettings()
  public init(named: Name) {}
  public func clearAllSettings() { shield.applicationCategories = nil }
}
