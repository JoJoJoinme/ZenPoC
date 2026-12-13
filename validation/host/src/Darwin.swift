import AuditIO
import Foundation
@_exported import Glibc

extension FileManager {
  public func containerURL(forSecurityApplicationGroupIdentifier group: String) -> URL? {
    guard group == "group.io.github.jojojoinme.zenpoc" else { return nil }
    return AuditIO.folder
  }
}
