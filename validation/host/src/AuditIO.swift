import Foundation

// All test data is generated for this run. Separate files stand in for separate
// services so killing the simulated app does not also delete their state.
public enum AuditIO {
  public static let folder: URL = {
    #if targetEnvironment(simulator)
    guard let group = Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String,
          group.hasPrefix("group.dev.zenpoc.lab."),
          let url = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)
    else { preconditionFailure("Expected a new test-only group container") }
    return url
    #elseif os(Linux)
    let path = ProcessInfo.processInfo.environment["ZEN_REVIEW_SANDBOX"]!
    return URL(fileURLWithPath: path, isDirectory: true)
    #else
    #error("AuditIO is for Linux tests or a disposable simulator only")
    #endif
  }()

  public static func url(_ file: String) -> URL { folder.appendingPathComponent(file) }

  public static func put<T: Encodable>(_ value: T, _ file: String) {
    let data = try! JSONEncoder().encode(value)
    try! data.write(to: url(file), options: .atomic)
  }

  public static func get<T: Decodable>(_ type: T.Type, _ file: String) -> T? {
    guard FileManager.default.fileExists(atPath: url(file).path) else { return nil }
    let data = try! Data(contentsOf: url(file))
    return try! JSONDecoder().decode(type, from: data)
  }
}
