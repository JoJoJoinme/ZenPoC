import AuditIO
import Foundation

// Fault injection lives only in the Linux test double. Pause after an
// individual simulated daemon write, while Zen still holds its ledger lock.
private func afterWrite(_ step: String) {
  if ProcessInfo.processInfo.environment["ZEN_REVIEW_AFTER_WRITE"] == step {
    FileHandle.standardOutput.write(Data("WRITE \(step)\n".utf8))
    _ = readLine()
  }
}

// Public, non-Sendable token just like the SDK import. Its wire format
// remains a synthetic string for compatibility with old Linux replays.
public struct ApplicationToken: Codable, Hashable, ExpressibleByStringLiteral {
  public let value: String
  public init(_ text: String) { value = text }
  public init(stringLiteral text: String) { value = text }
  public init(from decoder: Decoder) throws {
    value = try decoder.singleValueContainer().decode(String.self)
  }
  public func encode(to encoder: Encoder) throws {
    if ProcessInfo.processInfo.environment["ZEN_REVIEW_FAIL"] == "selection",
       value == "Unencodable" {
      throw EncodingError.invalidValue("token", .init(codingPath: [], debugDescription: "Invalid selection"))
    }
    var single = encoder.singleValueContainer()
    try single.encode(value)
  }
}
public struct ActivityCategoryToken { public init() {} }
public struct WebDomainToken { public init() {} }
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
public enum WebPolicy: Codable {
  case all(except: Set<String>)
  case unexpected
}
private func requestWeb(_ value: WebPolicy?, _ key: String) {
  let env = ProcessInfo.processInfo.environment
  if let value {
    if env["ZEN_REVIEW_IGNORE_WEB"] == key { return }
    AuditIO.put(value, key + ".json")
    afterWrite("set-" + key)
  } else if env["ZEN_REVIEW_IGNORE_WEB_CLEAR"] != key {
    try? FileManager.default.removeItem(at: AuditIO.url(key + ".json"))
    afterWrite("clear-" + key)
  }
}
public final class WebContentSettings {
  public var blockedByFilter: WebPolicy? {
    get { AuditIO.get(WebPolicy.self, "filter.json") }
    set { requestWeb(newValue, "filter") }
  }
}
public final class ShieldSettings {
  public var webDomainCategories: WebPolicy? {
    get { AuditIO.get(WebPolicy.self, "domains.json") }
    set { requestWeb(newValue, "domains") }
  }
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
        afterWrite("set-shield")
      } else if FileManager.default.fileExists(atPath: AuditIO.url("shield.json").path) {
        try! FileManager.default.removeItem(at: AuditIO.url("shield.json"))
        afterWrite("clear-shield")
      }
    }
  }
}
private func request(_ value: Bool?, _ key: String) {
  let env = ProcessInfo.processInfo.environment
  if value != nil && env["ZEN_REVIEW_IGNORE_GUARD"] == key { return }
  if value == nil && env["ZEN_REVIEW_IGNORE_GUARD_CLEAR"] == key { return }
  let name = key + ".json"
  if let value {
    AuditIO.put(value, name)
    afterWrite("set-" + key)
  } else {
    try? FileManager.default.removeItem(at: AuditIO.url(name))
    afterWrite("clear-" + key)
  }
}
public final class ApplicationSettings {
  public var denyAppRemoval: Bool? {
    get { AuditIO.get(Bool.self, "remove.json") }
    set { request(newValue, "remove") }
  }
}
public final class DateAndTimeSettings {
  public var requireAutomaticDateAndTime: Bool? {
    get { AuditIO.get(Bool.self, "automatic.json") }
    set { request(newValue, "automatic") }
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
        afterWrite(newValue ? "activate" : "deactivate")
      }
    }
  }
  public let shield = ShieldSettings()
  public let webContent = WebContentSettings()
  public let application = ApplicationSettings()
  public let dateAndTime = DateAndTimeSettings()
  public init(named: Name) {}
  public func clearAllSettings() {
    shield.applicationCategories = nil
    shield.webDomainCategories = nil
    webContent.blockedByFilter = nil
    application.denyAppRemoval = nil
    dateAndTime.requireAutomaticDateAndTime = nil
  }
}
