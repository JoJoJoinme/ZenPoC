import Foundation

public enum AuthorizationStatus: Sendable {
    case notDetermined, denied, approved, approvedWithDataAccess
}
public enum Member { case individual }
public enum SimulatedError: Error { case unavailable }

// MainActor isolation is enforced by the compiler and by the executor, even
// where Dispatch's main queue does not use the initial Linux thread.
@MainActor public final class AuthorizationCenter {
    public static let shared = AuthorizationCenter()
    public var scenarioStatus: AuthorizationStatus = .notDetermined
    public private(set) var reads = 0
    public private(set) var requests = 0
    public var authorizationStatus: AuthorizationStatus {
        MainActor.preconditionIsolated()
        reads += 1
        if let limit = ProcessInfo.processInfo.environment["ZEN_REVIEW_DENY_ON_READ"].flatMap(Int.init),
           reads >= limit { scenarioStatus = .denied }
        return scenarioStatus
    }
    public func requestAuthorization(for member: Member) async throws {
        MainActor.preconditionIsolated()
        requests += 1
        switch ProcessInfo.processInfo.environment["ZEN_REVIEW_REFRESH"] {
        case "approved": scenarioStatus = .approved
        case "denied": scenarioStatus = .denied
        default: throw SimulatedError.unavailable
        }
    }
}
