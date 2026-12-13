// Temporary entry point for a newly created CoreSimulator device only.
// Never launches an authorization dialog, applies settings, or registers a monitor.
#if targetEnvironment(simulator)
import Foundation
import SwiftUI
import DeviceActivity

@main
struct StorageProbe: App {
    var body: some Scene { WindowGroup { Probe() } }
}

private struct Probe: View {
    @State private var started = false
    @State private var outcome = "Checking shared storage…"

    var body: some View {
        Text(outcome).task {
            guard !started else { return }
            started = true
            do {
                guard let step = ProcessInfo.processInfo.environment["ZEN_STORAGE_STEP"],
                      let nonce = ProcessInfo.processInfo.environment["ZEN_STORAGE_NONCE"],
                      UUID(uuidString: nonce) != nil,
                      ["write", "update", "retire", "recover"].contains(step) else {
                    throw ZenError("Missing simulator trial identity.")
                }
                var record: [String: Any] = [
                    "step": step, "os": ProcessInfo.processInfo.operatingSystemVersionString,
                    "pid": ProcessInfo.processInfo.processIdentifier, "nonce": nonce,
                    "version": Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "none"
                ]
                if step == "write" { record["dates"] = try scheduleDates() }
                do {
                    try exerciseLedger(step, nonce: nonce, result: &record)
                    record["status"] = "matched"
                } catch {
                    record["status"] = "unavailable"
                    record["reason"] = error.localizedDescription
                }
                let documents = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                                            appropriateFor: nil, create: true)
                try JSONSerialization.data(withJSONObject: record, options: [.prettyPrinted, .sortedKeys])
                    .write(to: documents.appendingPathComponent("zen-storage-\(step).json"), options: .atomic)
                outcome = record["status"] as? String ?? "No observation"
            } catch { outcome = error.localizedDescription }
        }
    }

    private func exerciseLedger(_ step: String, nonce: String, result: inout [String: Any]) throws {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String,
              let root = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)
        else { throw ZenError("The App Group container is not available.") }
        result["group"] = group
        let record = root.appendingPathComponent("sessions-v1.json")
        let marker = root.appendingPathComponent("zen.lock")
        try SessionPersistence.withLock { locked in
            let state = try SessionPersistence.load(locked)
            guard state.sessions.isEmpty, state.pending.isEmpty, state.interrupted == nil else {
                throw ZenError("Unexpected nonempty ledger. Stopping without changes.")
            }
            switch step {
            case "write":
                guard !FileManager.default.fileExists(atPath: record.path), state.events.isEmpty else {
                    throw ZenError("Not a new simulator ledger.")
                }
                var blank = ZenSnapshot()
                blank.record(nonce)
                try SessionPersistence.save(blank, to: locked)
                let back = try SessionPersistence.load(locked)
                guard back.events.last?.message == nonce else { throw ZenError("Atomic readback failed.") }
            case "update", "retire":
                guard state.events.count == 1, state.events.first?.message == nonce else {
                    throw ZenError("The previous empty-session record was not retained.")
                }
                if step == "retire" {
                    locked.invalidate()
                    let after = try SessionPersistence.load(locked, observing: true)
                    guard after.phase == .recovering, !after.events.contains(where: { $0.message == nonce }) else {
                        throw ZenError("Retired ledger was still visible.")
                    }
                }
            case "recover":
                let stale = try SessionPersistence.load(locked, observing: true)
                guard state.phase == .failedSafe, stale.phase == .recovering,
                      !state.events.contains(where: { $0.message == nonce }) else {
                    throw ZenError("Invalidation did not survive the process boundary.")
                }
                try SessionPersistence.save(state, to: locked)
                let clean = try SessionPersistence.load(locked, observing: true)
                guard clean.phase == .failedSafe, !clean.events.contains(where: { $0.message == nonce }) else {
                    throw ZenError("Retired ledger was reactivated after cleanup.")
                }
            default: throw ZenError("Invalid trial.")
            }
            let excluded = try record.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup
            result["excludedFromBackup"] = excluded == true
            result["flagBytes"] = try marker.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? -1
            let values = try FileManager.default.attributesOfItem(atPath: record.path)
            if let level = values[.protectionKey] as? FileProtectionType {
                result["reportedProtection"] = level.rawValue
            }
        }
    }

    private func scheduleDates() throws -> [[String: Any]] {
        // Future instants exercise the real nextInterval implementation of
        // the installed iOS runtime. This does not call startMonitoring.
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        let after = Date().addingTimeInterval(86400 * 2)
        var instants: [(String, Date)] = []
        for zone in ["America/New_York", "Australia/Lord_Howe", "Europe/Berlin"] {
            guard let tz = TimeZone(identifier: zone),
                  let first = tz.nextDaylightSavingTimeTransition(after: after),
                  let second = tz.nextDaylightSavingTimeTransition(after: first.addingTimeInterval(86400)) else {
                throw ZenError("Missing time zone data.")
            }
            instants.append((zone + "-1", first))
            instants.append((zone + "-2", second))
        }
        let year = calendar.component(.year, from: after) + 1
        let newYear = calendar.date(from: DateComponents(year: year, month: 1, day: 1))!
        let leap = calendar.nextDate(after: after, matching: DateComponents(month: 2, day: 29, hour: 0),
                                     matchingPolicy: .strict)!
        instants += [("year", newYear), ("leap", leap)]
        var rows: [[String: Any]] = []
        for (label, center) in instants {
            for duration in [300.0, 960, 1800, 3600, 5400, 7200] {
                let start = center.addingTimeInterval(-duration / 2 + 0.25)
                let session = ZenSession(id: UUID(), startTime: start,
                                         endTime: ZenPolicy.deadline(start: start, duration: duration),
                                         allowedApplications: [])
                let pair = DeviceActivityScheduler.windows(for: session)
                for (kind, window) in [("primary", pair.primary), ("backup", pair.recovery)] {
                    let schedule = DeviceActivityScheduler.makeSchedule(window)
                    let returned = schedule.nextInterval
                    rows.append(["label": label, "duration": duration, "kind": kind,
                                 "windowStart": window.start.timeIntervalSince1970,
                                 "windowEnd": window.end.timeIntervalSince1970,
                                 "returnedStart": returned?.start.timeIntervalSince1970 ?? -1,
                                 "returnedEnd": returned?.end.timeIntervalSince1970 ?? -1,
                                 "warningSeconds": schedule.warningTime?.second ?? -1,
                                 "matches": DeviceActivityScheduler.matches(returned, window: window)])
                }
            }
        }
        return rows
    }
}
#else
#error("Simulator-only shared container diagnostic")
#endif
