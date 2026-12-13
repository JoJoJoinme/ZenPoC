import Darwin
import Dispatch
import Foundation

// All ledger changes and all writes to the dedicated ManagedSettings store
// share this advisory lock. Atomic replacement changes the JSON inode, hence
// the use of a separate permanent lock file.
enum SessionPersistence {
    static func withLock<T>(waitSeconds: Int = 1, _ action: (URL) throws -> T) throws -> T {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "ZenAppGroup") as? String,
              let directory = FileManager.default.containerURL(
                forSecurityApplicationGroupIdentifier: group
              ) else {
            throw ZenError("暂时无法读取本机专注记录。请解锁 iPhone 后重试。")
        }
        let descriptor = open(directory.appendingPathComponent("zen.lock").path, O_CREAT | O_RDWR, 0o600)
        guard descriptor >= 0 else { throw posixError() }
        defer { close(descriptor) }
        // A suspended process can still hold its descriptor. Do not spend
        // the monitor extension's entire execution budget waiting for it.
        let deadline = DispatchTime.now() + .seconds(waitSeconds)
        while flock(descriptor, LOCK_EX | LOCK_NB) != 0 {
            guard errno == EWOULDBLOCK || errno == EINTR else { throw posixError() }
            guard DispatchTime.now() < deadline else {
                throw ZenError("系统正在处理另一项专注操作。请稍后重试。")
            }
            usleep(10_000)
        }
        defer { flock(descriptor, LOCK_UN) }
        return try action(directory.appendingPathComponent("sessions-v1.json"))
    }

    static func load(_ url: URL) throws -> ZenSnapshot {
        do {
            let state = try JSONDecoder().decode(ZenSnapshot.self, from: Data(contentsOf: url))
            // Valid JSON can still contain an impossible interval or two
            // competing records for one monitor name. Do not enforce it.
            var items = state.sessions + state.pending
            if let interrupted = state.interrupted {
                guard interrupted.isStrict, interrupted.allowedApplications.isEmpty else {
                    throw DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "Invalid interrupted timer"))
                }
                items.append(interrupted)
            }
            guard Set(items.map(\.id)).count == items.count, items.allSatisfy({ item in
                let duration = item.endTime.timeIntervalSince(item.startTime)
                return (30...7201).contains(duration) && item.startTime >= .distantPast &&
                    item.endTime <= .distantFuture
            }) else {
                throw DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "Invalid Zen interval"))
            }
            return state
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return ZenSnapshot()
        }
    }

    // File protection may still be in effect after a restart. A permission
    // error is neither proof of an empty ledger nor a user revocation.
    static func awaitingUnlock(_ error: Error) -> Bool {
        let ns = error as NSError
        if ns.domain == NSPOSIXErrorDomain {
            return ns.code == Int(EACCES) || ns.code == Int(EPERM)
        }
        return ns.domain == NSCocoaErrorDomain && ns.code == CocoaError.fileReadNoPermission.rawValue
    }

    static func save(_ state: ZenSnapshot, to url: URL) throws {
        try JSONEncoder().encode(state).write(
            to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication]
        )
        // Rules and opaque selection tokens belong to this device only.
        #if !os(Linux)
        var target = url
        var attributes = URLResourceValues()
        attributes.isExcludedFromBackup = true
        try target.setResourceValues(attributes)
        #endif
    }

    private static func posixError() -> Error {
        NSError(domain: NSPOSIXErrorDomain, code: Int(errno))
    }
}
