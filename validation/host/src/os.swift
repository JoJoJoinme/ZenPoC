import Foundation

public struct Logger: Sendable {
  public init(subsystem: String, category: String) {}
  public func error(_ message: String) {
    FileHandle.standardError.write(Data((message + "\n").utf8))
  }
  public func notice(_ message: String) {}
}
public enum LogPrivacy { case `public`, `private` }
extension DefaultStringInterpolation {
  public mutating func appendInterpolation(_ value: String, privacy: LogPrivacy) {
    appendInterpolation(value)
  }
}
