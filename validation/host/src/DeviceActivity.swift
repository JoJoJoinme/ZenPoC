import AuditIO
import Foundation

public struct DeviceActivityName: Hashable, Codable {
  public let rawValue: String
  public init(_ name: String) { rawValue = name }
}
public struct DeviceActivitySchedule {
  public let nextInterval: DateInterval?
  public let warningTime: DateComponents?
  public init(intervalStart: DateComponents, intervalEnd: DateComponents, repeats: Bool,
              warningTime: DateComponents? = nil) {
    precondition(!repeats)
    self.warningTime = warningTime
    // This double only converts Gregorian components. It cannot test
    // Apple's registration rules, scheduling, time zones, or wakeups.
    if ProcessInfo.processInfo.environment["ZEN_REVIEW_NO_INTERVAL"] == "1" {
      nextInterval = nil
    } else {
      nextInterval = DateInterval(start: intervalStart.date!, end: intervalEnd.date!)
    }
  }
}

public final class DeviceActivityCenter {
  public init() {}
  public var activities: [DeviceActivityName] {
    Array(AuditIO.get([DeviceActivityName].self, "monitors.json") ?? [])
  }
  public enum SimulatedError: Error { case registration }
  public func startMonitoring(_ name: DeviceActivityName, during schedule: DeviceActivitySchedule)
    throws
  {
    let step = name.rawValue.hasPrefix("zen.session.recovery.") ? "backup" : "primary"
    AuditIO.put(schedule.warningTime?.second ?? 0, step + "-warning.json")
    let first = step + "-transient.json"
    if ProcessInfo.processInfo.environment["ZEN_REVIEW_TRANSIENT"] == step,
       AuditIO.get(Bool.self, first) != true {
      AuditIO.put(true, first)
      throw SimulatedError.registration
    }
    if ProcessInfo.processInfo.environment["ZEN_REVIEW_FAIL"] == step {
      throw SimulatedError.registration
    }
    if ProcessInfo.processInfo.environment["ZEN_REVIEW_DROP"] != step {
      AuditIO.put(activities.filter { $0 != name } + [name], "monitors.json")
      if ProcessInfo.processInfo.environment["ZEN_REVIEW_PAUSE"] == step {
        FileHandle.standardOutput.write(Data("REGISTERED\n".utf8))
        _ = readLine()
      }
    }
  }
  public func stopMonitoring(_ names: [DeviceActivityName]) {
    AuditIO.put(activities.filter { !names.contains($0) }, "monitors.json")
  }
}

open class DeviceActivityMonitor {
  public init() {}
  open func intervalDidStart(for activity: DeviceActivityName) {}
  open func intervalDidEnd(for activity: DeviceActivityName) {}
  open func intervalWillStartWarning(for activity: DeviceActivityName) {}
  open func intervalWillEndWarning(for activity: DeviceActivityName) {}
}
