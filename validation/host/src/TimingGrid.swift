import Foundation
import ManagedSettings

@main
struct TimingGrid {
  static func main() throws {
    let origin = Date(timeIntervalSince1970: 1_800_000_000)
    var grid: [[String: Any]] = []
    for minutes in [5, 16, 30, 60, 90, 120] {
      let duration = Double(minutes * 60)
      for previousUptime in [60.0, 600.0, 3600.0, 86400.0] {
        let session = ZenSession(
          id: UUID(), startTime: origin,
          endTime: origin.addingTimeInterval(duration),
          allowedApplications: [], continuousStart: previousUptime)
        for fraction in [0.1, 0.25, 0.5, 0.75] {
          let rebootAfter = duration * fraction
          let offline = 30.0
          let uptimeAtEnd = duration - rebootAfter - offline
          let atEnd = session.timing(
            at: origin.addingTimeInterval(duration), continuous: uptimeAtEnd)
          let backup = session.timing(
            at: origin.addingTimeInterval(duration + 60), continuous: uptimeAtEnd + 60)
          grid.append([
            "durationMinutes": minutes, "uptimeAtStart": previousUptime,
            "rebootAt": rebootAfter, "stoppedSeconds": offline,
            "uptimeAtEnd": uptimeAtEnd, "basis": atEnd.basis,
            "remainingAtEnd": atEnd.remaining,
            "remainingAtEndPlus60IfNoEarlierCallback": backup.remaining,
          ])
        }
      }
    }
    let data = try JSONSerialization.data(
      withJSONObject: grid, options: [.prettyPrinted, .sortedKeys])
    FileHandle.standardOutput.write(data)
  }
}
