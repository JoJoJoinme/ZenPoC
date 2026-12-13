// Simulator-only CI entry point. Replaces App/ZenApp.swift in a temporary project copy.
#if targetEnvironment(simulator)
import SwiftUI
import UIKit
import Foundation
import FamilyControls
import ManagedSettings
import DeviceActivity
import LocalAuthentication

@main
struct ZenAuthorizationProbe: App {
    var body: some Scene { WindowGroup { ProbeView() } }
}

private struct ProbeView: View {
    @State private var started = false
    @State private var picker = false
    @State private var selection = FamilyActivitySelection()
    @State private var displayed = "Waiting for foreground"
    private let minimal = CommandLine.arguments.contains("--authorization-only")
    private let readOnly = CommandLine.arguments.contains("--read-only")
    private let startRequested = CommandLine.arguments.contains("--start")
    private let startUponApproval = CommandLine.arguments.contains("--consent-start-if-authorized")

    private var observationFile: String {
        if readOnly { return "zen-observation.json" }
        return startRequested ? "zen-session.json" : "zen-authorization.json"
    }

    var body: some View {
        Group {
            if minimal {
                // Control experiment without a picker or a capability check
                // before the Screen Time request. No session is started.
                Text(displayed)
            } else {
                VStack { Text("Zen simulator probe").font(.headline); Text(displayed) }
                    .familyActivityPicker(isPresented: $picker, selection: $selection)
            }
        }
            .task { @MainActor in
                guard !started else { return }
                started = true
                do {
                    if readOnly {
                        try observe()
                    } else {
                        while UIApplication.shared.applicationState != .active {
                            try await Task.sleep(nanoseconds: 100_000_000)
                        }
                        if startRequested {
                            try await startSession()
                        } else {
                            let approved = try await authorize()
                            if approved && startUponApproval && !minimal { try await startSession() }
                        }
                    }
                } catch {
                    // Disk/JSON failures remain visible even if the file itself could not be written.
                    displayed = error.localizedDescription
                    NSLog("Zen simulator probe: %@", error.localizedDescription)
                }
            }
    }

    @MainActor
    private func write(_ stage: String, _ extra: [String: Any] = [:], filename: String? = nil) throws {
        var record = extra
        record["stage"] = stage
        record["timeUTCSeconds"] = Date().timeIntervalSince1970
        record["pid"] = ProcessInfo.processInfo.processIdentifier
        record["os"] = ProcessInfo.processInfo.operatingSystemVersionString
        record["authorizationStatus"] = String(describing: AuthorizationCenter.shared.authorizationStatus)
        let directory = try FileManager.default.url(for: .documentDirectory, in: .userDomainMask,
                                                    appropriateFor: nil, create: true)
        let file = directory.appendingPathComponent(filename ?? observationFile)
        try JSONSerialization.data(withJSONObject: record, options: [.prettyPrinted, .sortedKeys])
            .write(to: file, options: .atomic)
        displayed = stage
    }

    private func errorInfo(_ error: Error) -> [String: Any] {
        let value = error as NSError
        var result: [String: Any] = ["swiftType": String(reflecting: type(of: error)), "domain": value.domain,
                                      "code": value.code, "description": value.localizedDescription]
        if let underlying = value.userInfo[NSUnderlyingErrorKey] as? NSError {
            result["underlying"] = ["domain": underlying.domain, "code": underlying.code,
                                    "description": underlying.localizedDescription] as [String: Any]
        }
        return result
    }

    private func store() -> [String: Any] {
        let configured = ManagedSettingsStore(named: .init("zen.sessions")).shield.applicationCategories
        switch configured {
        case nil: return ["rule": "unset"]
        case .all(let exceptions)?: return ["rule": "all", "exceptionCount": exceptions.count]
        default: return ["rule": "other"]
        }
    }

    private func deviceCapability() -> [String: Any] {
        let localAuth = LAContext()
        var capabilityError: NSError?
        let deviceAuthAvailable = localAuth.canEvaluatePolicy(.deviceOwnerAuthentication, error: &capabilityError)
        var deviceAuth: [String: Any] = ["available": deviceAuthAvailable]
        if let capabilityError {
            deviceAuth["error"] = errorInfo(capabilityError)
        }
        return deviceAuth
    }

    @MainActor
    private func authorize() async throws -> Bool {
        let center = AuthorizationCenter.shared
        let before = String(describing: center.authorizationStatus)
        let start = ProcessInfo.processInfo.systemUptime
        let deviceAuth = minimal ? ["checked": false] as [String: Any] : deviceCapability()
        try write("requesting", ["before": before, "deviceOwnerAuthentication": deviceAuth])
        do {
            try await center.requestAuthorization(for: .individual)
        } catch {
            try write("authorizationError", ["before": before, "error": errorInfo(error), "deviceOwnerAuthentication": deviceAuth,
                      "authorizationSeconds": ProcessInfo.processInfo.systemUptime - start])
            return false
        }
        let approved = center.authorizationStatus.permitsZenSessions
        try write(approved ? "authorized" : "unapproved",
                  ["before": before, "deviceOwnerAuthentication": deviceAuth, "authorizationSeconds": ProcessInfo.processInfo.systemUptime - start])
        return approved
    }

    @MainActor
    private func startSession() async throws {
        guard AuthorizationCenter.shared.authorizationStatus.permitsZenSessions else {
            try write("unapproved", filename: "zen-session.json")
            return
        }
        // A real non-empty choice is required, including on the simulator.
        // Never manufacture an opaque token or weaken production safeguards.
        try write("needsAppSelection", filename: "zen-session.json")
        picker = true
        while picker { try await Task.sleep(nanoseconds: 200_000_000) }
        guard !selection.applicationTokens.isEmpty, selection.categoryTokens.isEmpty,
              selection.webDomainTokens.isEmpty else {
            try write("sessionError", ["reason": "No individual application selected"], filename: "zen-session.json")
            return
        }
        try write("startingSession", filename: "zen-session.json")
        var info: [String: Any] = [:]
        do {
            let payload = try JSONEncoder().encode(selection.applicationTokens)
            let tokens = try JSONDecoder().decode(Set<ApplicationToken>.self, from: payload)
            let snapshot = try await ZenEngine.start(duration: 300, allowedApplications: tokens)
            info["store"] = store()
            info["registered"] = DeviceActivityCenter().activities.map(\.rawValue)
            if let session = snapshot.sessions.last {
                info["session"] = session.id.uuidString
                info["deadlineUTCSeconds"] = session.endTime.timeIntervalSince1970
            }
            try write("sessionStarted", info, filename: "zen-session.json")
        } catch {
            info["error"] = errorInfo(error)
            try write("sessionError", info, filename: "zen-session.json")
        }
    }

    @MainActor
    private func observe() throws {
        do {
            let before = store()
            let snapshot = try ZenEngine.snapshot()
            let encoder = JSONEncoder()
            encoder.dateEncodingStrategy = .iso8601
            let encoded = try JSONSerialization.jsonObject(with: encoder.encode(snapshot))
            try write("observed", ["store": before, "snapshot": encoded,
                                   "registered": DeviceActivityCenter().activities.map(\.rawValue)])
        } catch {
            try write("observationError", ["error": errorInfo(error)])
        }
    }
}
#else
#error("The temporary authorization probe may only be built for an iOS simulator.")
#endif
