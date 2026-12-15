import AuditIO
import DeviceActivity
import FamilyControls
import Foundation
import ManagedSettings

@main
struct Host {
  @MainActor static func main() async throws {
    let arguments = CommandLine.arguments
    let operation = arguments[1]
    let model = SessionModel()
    let ledger = ProcessInfo.processInfo.environment["ZEN_REVIEW_GROUP"] == "separate"
      ? AuditIO.url("group/sessions-v1.json") : AuditIO.url("sessions-v1.json")
    switch ProcessInfo.processInfo.environment["ZEN_REVIEW_AUTH"] {
    case "approved": AuthorizationCenter.shared.scenarioStatus = .approved
    case "approvedWithDataAccess":
      AuthorizationCenter.shared.scenarioStatus = .approvedWithDataAccess
    case "denied": AuthorizationCenter.shared.scenarioStatus = .denied
    default: AuthorizationCenter.shared.scenarioStatus = .notDetermined
    }
    var result: [String: Any] = ["operation": operation]
    do {
      switch operation {
      case "arm", "arm-hold", "resume", "resume-standard", "resume-stale":
        let allow = Set(arguments.dropFirst(3).map { ApplicationToken($0) })
        let resume = operation.hasPrefix("resume")
        let strict = resume ? operation != "resume-standard" :
          ProcessInfo.processInfo.environment["ZEN_REVIEW_STRICT"] == "1"
        var target: UUID?
        if resume {
          let state = try ZenEngine.snapshot()
          target = operation == "resume-stale" ? UUID() : (state.interrupted?.id ?? UUID())
        }
        let mode: ZenFocusMode = ProcessInfo.processInfo.environment["ZEN_REVIEW_HARD"] == "1" ? .hard : .custom
        try await model.start(seconds: Int(arguments[2])!, exceptions: allow, strict: strict, mode: mode, resuming: target)
        result["startReturned"] = true
      case "enter", "tick":
        await model.read(
          foregroundEntry: operation == "enter",
          revoked: AuthorizationCenter.shared.scenarioStatus == .denied)
        if ProcessInfo.processInfo.environment["ZEN_REVIEW_REFRESH"] != nil {
          try await Task.sleep(nanoseconds: 400_000_000)
        }
      case "erase-history":
        try await model.eraseHistory()
      case "inspect":
        let value = try ZenEngine.snapshot()
        result["readOnlyPhase"] = value.phase.rawValue
        result["expirySummary"] = value.expirySummary
      case "corrupt-ledger":
        try Data("{".utf8).write(to: ledger)
      case "registered-no-backup", "registered-no-primary":
        let names = DeviceActivityCenter().activities
        DeviceActivityCenter().stopMonitoring(
          names.filter {
            $0.rawValue.contains("recovery.") == (operation == "registered-no-backup")
          })
      case "clock":
        // Offset only the ledger inputs, not engine code or system time.
        let elapsedWall = Double(arguments[2])!
        let elapsedUptime = Double(arguments[3])!
        let duration = Double(arguments[4])!
        let index = arguments.count == 6 ? Int(arguments[5])! : 0
        try SessionPersistence.withLock { url in
          var snapshot = try SessionPersistence.load(url)
          let old = index == -1 ? snapshot.interrupted! : snapshot.sessions[index]
          let start = Date().addingTimeInterval(-elapsedWall)
          let adjusted = ZenSession(
            id: old.id, startTime: start, endTime: start.addingTimeInterval(duration),
            allowedApplications: old.allowedApplications,
            continuousStart: ZenPolicy.continuousTime()! - elapsedUptime, strict: old.isStrict, mode: old.mode)
          if index == -1 { snapshot.interrupted = adjusted } else { snapshot.sessions[index] = adjusted }
          try SessionPersistence.save(snapshot, to: url)
        }
      case "probe-time":
        let start = Date(timeIntervalSince1970: 1_800_000_000)
        let duration = Double(arguments[2])!
        let origin = Double(arguments[3])!
        let elapsed = Double(arguments[4])!
        let current = Double(arguments[5])!
        let session = ZenSession(
          id: UUID(), startTime: start, endTime: start.addingTimeInterval(duration),
          allowedApplications: [], continuousStart: origin)
        let time = session.timing(at: start.addingTimeInterval(elapsed), continuous: current)
        result["timing"] = ["remaining": time.remaining, "basis": time.basis] as [String: Any]
      case "hold-lock":
        try SessionPersistence.withLock { _ in
          FileHandle.standardOutput.write(Data("LOCKED\n".utf8))
          _ = readLine()
        }
      default:
        fatalError("Unknown fixture")
      }
    } catch {
      result["error"] = error.localizedDescription
    }
    result["authorizationReadsOnMainActor"] = AuthorizationCenter.shared.reads
    result["requests"] = AuthorizationCenter.shared.requests
    if let snapshot = model.snapshot {
      result["modelPhase"] = snapshot.phase.rawValue
      result["modelActiveCount"] = snapshot.sessions.count
    }
    if let error = model.readError { result["readError"] = error }
    if operation != "corrupt-ledger" {
      do {
        let stored = try SessionPersistence.withLock { try SessionPersistence.load($0) }
        result["phase"] = stored.phase.rawValue
        result["ready"] = stored.isReady
        result["storedCount"] = stored.sessions.count
        result["pending"] = stored.pending.count
        if let interrupted = stored.interrupted {
          result["interruptedUntil"] = interrupted.endTime.timeIntervalSince1970
          result["interruptedTokens"] = interrupted.allowedApplications.count
          result["interruptedMode"] = interrupted.mode.rawValue
        }
        result["events"] = stored.events.suffix(5).map(\.message)
        if let first = stored.sessions.first {
          let windows = DeviceActivityScheduler.windows(for: first)
          result["primaryDuration"] = windows.primary.duration
          result["strict"] = first.isStrict
          result["mode"] = first.mode.rawValue
          result["backupOffset"] = windows.recovery.start.timeIntervalSince(first.endTime)
          result["deadline"] = first.endTime.timeIntervalSince1970
          result["remaining"] = first.timing().remaining
        }
      } catch {
        result["ledgerReadError"] = error.localizedDescription
      }
    }
    result["registered"] = DeviceActivityCenter().activities.count
    let store = ManagedSettingsStore(named: .init("zen.sessions"))
    result["denyRemoval"] = store.application.denyAppRemoval == true
    result["automaticTime"] = store.dateAndTime.requireAutomaticDateAndTime == true
    result["storeActive"] = store.isActive
    for (name, policy) in [("domains", store.shield.webDomainCategories),
                           ("filter", store.webContent.blockedByFilter)] {
      switch policy {
      case .all(let exceptions)?: result[name] = exceptions.isEmpty ? "all" : "exceptions"
      case nil: result[name] = "none"
      default: result[name] = "unexpected"
      }
    }
    if case .all(let exceptions)? = ManagedSettingsStore(named: .init("zen.sessions")).shield
      .applicationCategories
    {
      result["shield"] = "allExcept"
      result["allow"] = exceptions.map(\.value).sorted()
    } else {
      result["shield"] = "none"
    }
    let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
    FileHandle.standardOutput.write(data + Data([10]))
    if operation == "arm-hold" { _ = readLine() }
  }
}
