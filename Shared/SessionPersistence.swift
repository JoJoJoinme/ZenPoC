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
            throw ZenError("无法访问 App Group，请核对两个 target 的签名与 ZenAppGroup。")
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
                throw ZenError("会话台账锁超时，可能有进程在持锁时被暂停。")
            }
            usleep(10_000)
        }
        defer { flock(descriptor, LOCK_UN) }
        return try action(directory.appendingPathComponent("sessions-v1.json"))
    }

    static func load(_ url: URL) throws -> ZenSnapshot {
        do {
            return try JSONDecoder().decode(ZenSnapshot.self, from: Data(contentsOf: url))
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return ZenSnapshot()
        }
    }

    static func save(_ state: ZenSnapshot, to url: URL) throws {
        try JSONEncoder().encode(state).write(
            to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication]
        )
    }

    private static func posixError() -> Error {
        NSError(domain: NSPOSIXErrorDomain, code: Int(errno))
    }
}
