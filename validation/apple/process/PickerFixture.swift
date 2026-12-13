// This module is compiled as LabPermission for a separately identified simulator app.
// There is no system picker, entitlement, grant, usage access or device policy.
#if targetEnvironment(simulator)
import Foundation
import SwiftUI
import LabSettings

public enum AuthorizationStatus {
    case notDetermined, approved, approvedWithDataAccess, denied
}

public enum Member { case individual }

@MainActor public final class AuthorizationCenter: ObservableObject {
    public static let shared = AuthorizationCenter()
    @Published public private(set) var authorizationStatus: AuthorizationStatus = {
        switch ProcessInfo.processInfo.environment["ZEN_LAB_CONSENT"] {
        case "approved": return .approved
        case "denied": return .denied
        default: return .notDetermined
        }
    }()

    public func requestAuthorization(for member: Member) async throws {
        authorizationStatus = .approved
    }
}

public struct FamilyActivitySelection {
    public var applicationTokens = Set<ApplicationToken>()
    public var webDomainTokens = Set<String>()
    public var categoryTokens = Set<String>()
    public init() {}
}

public extension Label where Title == Text, Icon == Image {
    init(_ token: ApplicationToken) {
        self.init(token.value, systemImage: "testtube.2")
    }
}

private struct Picker: View {
    @Binding var chosen: FamilyActivitySelection
    @Binding var presenting: Bool

    func apply(_ names: [String], category: Bool = false, website: Bool = false) {
        var value = FamilyActivitySelection()
        value.applicationTokens = Set(names.map { ApplicationToken($0) })
        if category { value.categoryTokens.insert("Fixture") }
        if website { value.webDomainTokens.insert("Fixture") }
        chosen = value
        presenting = false
    }

    var body: some View {
        VStack(spacing: 24) {
            Text("测试数据 · 不会启用系统屏蔽")
            Button("Fixture A") { apply(["测试 A"]) }
            Button("Fixture B") { apply(["测试 B"]) }
            Button("Fixture Category") { apply(["测试 A"], category: true) }
            Button("Fixture Web") { apply(["测试 A"], website: true) }
            Button("Fixture Clear") { apply([]) }
        }
        .buttonStyle(.bordered)
    }
}

public extension View {
    func familyActivityPicker(isPresented: Binding<Bool>, selection: Binding<FamilyActivitySelection>) -> some View {
        sheet(isPresented: isPresented) { Picker(chosen: selection, presenting: isPresented) }
    }
}
#else
#error("Simulator fixture only")
#endif
