import AuditIO
import Foundation
@_exported import Glibc

extension FileManager {
  public func containerURL(forSecurityApplicationGroupIdentifier group: String) -> URL? {
    guard group == "group.io.github.jojojoinme.zenpoc" else { return nil }
    let injection = ProcessInfo.processInfo.environment["ZEN_REVIEW_GROUP"]
    if injection == "absent" { return nil }
    if injection == "separate" { return AuditIO.url("group") }
    return AuditIO.folder
  }
}
