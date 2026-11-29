import FamilyControls
import ManagedSettings
import SwiftUI

@main
struct ZenApp: App {
    var body: some Scene {
        WindowGroup { SessionView() }
    }
}

// Disk and Screen Time calls can wait for the monitor extension's transaction.
private actor SessionClient {
    func read() throws -> ZenSnapshot {
        try ZenEngine.snapshot()
    }

    func start(seconds: Int, exceptions: Set<ApplicationToken>) throws -> ZenSnapshot {
        try ZenEngine.start(duration: TimeInterval(seconds), allowedApplications: exceptions)
    }

    func recover(source: String) throws -> ZenSnapshot {
        try ZenEngine.reconcile(source: source)
    }
}

@MainActor
private final class SessionModel: ObservableObject {
    @Published private(set) var snapshot: ZenSnapshot?
    @Published private(set) var readError: String?
    @Published private(set) var busy = false
    private let client = SessionClient()
    private var revision = 0

    func read(foregroundEntry: Bool, revoked: Bool) async {
        guard !busy else { return }
        let observedRevision = revision
        do {
            let value = try await client.read()
            guard observedRevision == revision else { return }
            // Log foreground repairs separately from device or shield callbacks.
            let staleAdmission = value.pending.contains {
                $0.endTime.timeIntervalSince($0.startTime) - $0.timing().remaining > 60 || $0.timing().isExpired
            }
            if value.phase == .recovering || staleAdmission ||
                (foregroundEntry && !value.sessions.isEmpty) || (revoked && !value.sessions.isEmpty) {
                await recover(source: "app.foregroundRecovery")
            } else {
                snapshot = value
                readError = nil
            }
        } catch {
            guard observedRevision == revision else { return }
            snapshot = nil
            readError = error.localizedDescription
            if foregroundEntry { await recover(source: "app.foregroundRecovery") }
        }
    }

    func start(seconds: Int, exceptions: Set<ApplicationToken>) async throws {
        guard !busy else { throw ActionError.inProgress }
        revision += 1
        busy = true
        defer { busy = false }
        snapshot = try await client.start(seconds: seconds, exceptions: exceptions)
        readError = nil
    }

    func recover(source: String = "app.manualRecovery") async {
        guard !busy else { return }
        revision += 1
        busy = true
        defer { busy = false }
        do {
            snapshot = try await client.recover(source: source)
            readError = nil
        } catch {
            snapshot = nil
            readError = error.localizedDescription
        }
    }

    private enum ActionError: LocalizedError {
        case inProgress
        var errorDescription: String? { "正在写入规则，请稍候。" }
    }
}

private enum Panel: String, Identifiable {
    case start, overlap, evidence
    var id: Self { self }
}

private struct SessionView: View {
    @Environment(\.scenePhase) private var scenePhase
    @ObservedObject private var authorization = AuthorizationCenter.shared
    @StateObject private var model = SessionModel()
    @State private var panel: Panel?
    @State private var requestingAccess = false
    @State private var authorizationError: String?

    var body: some View {
        NavigationStack {
            List {
                if let error = model.readError {
                    Section("共享状态读取异常") {
                        Text(error)
                        recoveryButton
                    }
                }
                if let snapshot = model.snapshot {
                    if snapshot.sessions.isEmpty {
                        Section("准备") {
                            Text("选择专注时段内仍可打开的 App，然后开始计时。")
                            accessStatus
                            if authorization.authorizationStatus.permitsZenSessions {
                                Button("选择白名单和时长") { panel = .start }
                                    .disabled(model.busy || model.readError != nil)
                            } else {
                                Button("授权屏幕使用时间") {
                                    Task { await requestAccess() }
                                }
                                .disabled(requestingAccess)
                            }
                            if let error = authorizationError {
                                Text(error).foregroundStyle(.red)
                            }
                        }
                        if snapshot.phase == .arming || snapshot.phase == .recovering ||
                            snapshot.phase == .expired {
                            Section { recoveryButton }
                        }
                    } else {
                        lockedSections(snapshot)
                    }
                    Section {
                        Button("查看实验日志") { panel = .evidence }
                        LabeledContent("会话核对结果", value: snapshot.phase.rawValue)
                    }
                } else if model.readError == nil {
                    ProgressView("读取会话")
                }
            }
            .navigationTitle("Zen Mode")
            .sheet(item: $panel) { current in
                switch current {
                case .start, .overlap:
                    RuleEditor(model: model, isOverlap: current == .overlap)
                case .evidence:
                    EvidenceView(events: model.snapshot?.events ?? [])
                }
            }
        }
        // The foreground is another chance to repair a missed or interrupted release.
        .task(id: scenePhase) {
            guard scenePhase == .active else { return }
            var entering = true
            while !Task.isCancelled {
                await model.read(foregroundEntry: entering, revoked: authorization.authorizationStatus == .denied)
                entering = false
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
        }
    }

    private var accessStatus: some View {
        let text: String
        let status = authorization.authorizationStatus
        if status.permitsZenSessions {
            text = "已授权"
        } else if status == .denied {
            text = "已拒绝，可在系统设置中更改"
        } else if status == .notDetermined {
            text = "待授权"
        } else {
            text = "未识别的授权状态"
        }
        return LabeledContent("屏幕使用时间", value: text)
    }

    private func requestAccess() async {
        requestingAccess = true
        defer { requestingAccess = false }
        do {
            try await authorization.requestAuthorization(for: .individual)
            authorizationError = nil
        } catch {
            authorizationError = error.localizedDescription
        }
    }

    @ViewBuilder
    private func lockedSections(_ snapshot: ZenSnapshot) -> some View {
        Section("会话") {
            ForEach(snapshot.sessions.sorted { $0.endTime < $1.endTime }, id: \.id) { session in
                VStack(alignment: .leading, spacing: 4) {
                    TimelineView(.periodic(from: .now, by: 1)) { clock in
                        let seconds = Int(ceil(session.timing(at: clock.date).remaining))
                        Text(seconds == 0 ? "期限已到，等待核对" :
                             String(format: "%02d:%02d", seconds / 60, seconds % 60))
                            .font(.title.monospacedDigit())
                    }
                    Text("原定截止 \(session.endTime.formatted(date: .abbreviated, time: .standard))")
                        .font(.caption)
                }
            }
            Text("会话内无法提前结束。")
            accessStatus
        }
        Section("所有未清理规则共同允许的 App") {
            let exceptions = ZenPolicy.allowedApplications(snapshot.sessions.map(\.allowedApplications)) ?? []
            if exceptions.isEmpty {
                Text("没有显式 App 例外")
            }
            ForEach(Array(exceptions), id: \.self) { token in Label(token) }
        }
        if snapshot.sessions.contains(where: { $0.timing().isExpired }) ||
            snapshot.phase == .arming || snapshot.phase == .recovering {
            Section {
                recoveryButton
            } footer: {
                Text("重试会核对当前规则，并在日志中标明前台恢复。")
            }
        }
        #if DEBUG
        if snapshot.sessions.count < 8 && snapshot.sessions.allSatisfy({ !$0.timing().isExpired }) {
            Section("重叠规则实验") {
                Button("叠加实验规则") { panel = .overlap }
                    .disabled(model.busy || !authorization.authorizationStatus.permitsZenSessions)
            }
        }
        #endif
    }

    private var recoveryButton: some View {
        Button("运行前台恢复") { Task { await model.recover() } }
            .disabled(model.busy)
    }
}

private struct RuleEditor: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var model: SessionModel
    let isOverlap: Bool
    @ObservedObject private var authorization = AuthorizationCenter.shared
    @State private var selection = FamilyActivitySelection()
    @State private var showPicker = false
    @State private var errorMessage: String?
    #if DEBUG
    private let choices = [30, 60, 180, 300, 960, 1800, 3600, 5400, 7200]
    @State private var seconds = 300
    #elseif ZEN_ACCEPTANCE
    private let choices = [300, 960]
    @State private var seconds = 300
    #else
    private let choices = [1800, 3600, 5400, 7200]
    @State private var seconds = 1800
    #endif

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Button("选择允许的 App") { showPicker = true }
                    ForEach(Array(selection.applicationTokens), id: \.self) { token in Label(token) }
                    if selection.applicationTokens.isEmpty {
                        Text("当前没有显式 App 例外").foregroundStyle(.secondary)
                    }
                    if let reason = selectionIssue { Text(reason).foregroundStyle(.red) }
                } header: {
                    Text("白名单")
                } footer: {
                    Text("展开分类并点选具体 App。请逐项验证电话、信息和地图在设备上的实际可用性。")
                }
                Section {
                    Picker("持续时长", selection: $seconds) {
                        ForEach(choices, id: \.self) { option in
                            Text(durationLabel(option)).tag(option)
                        }
                    }
                } footer: {
                    if seconds < 900 {
                        Text("短时组使用已开始的监控区间。16 分钟组用于对照。")
                    }
                }
                Section {
                    Button("开始 \(durationLabel(seconds)) Zen") {
                        Task {
                            do {
                                try await model.start(seconds: seconds, exceptions: selection.applicationTokens)
                                dismiss()
                            } catch {
                                errorMessage = error.localizedDescription
                            }
                        }
                    }
                    .disabled(model.busy || selectionIssue != nil || !authorization.authorizationStatus.permitsZenSessions)
                    if let error = errorMessage { Text(error).foregroundStyle(.red) }
                } footer: {
                    if isOverlap {
                        Text("两条规则各自到期。重叠期间只允许两份白名单中共有的 App。")
                    }
                }
            }
            .disabled(model.busy)
            .navigationTitle(isOverlap ? "叠加实验规则" : "配置 Zen")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("返回") { dismiss() }.disabled(model.busy)
                }
            }
            .familyActivityPicker(isPresented: $showPicker, selection: $selection)
        }
        .interactiveDismissDisabled(model.busy)
    }

    private var selectionIssue: String? {
        if !selection.categoryTokens.isEmpty || !selection.webDomainTokens.isEmpty {
            return "请取消整类和网站选项，仅保留具体 App。"
        }
        return selection.applicationTokens.count > 50 ? "最多可选择 50 个 App。" : nil
    }

    private func durationLabel(_ seconds: Int) -> String {
        seconds < 60 ? "\(seconds) 秒" : "\(seconds / 60) 分钟"
    }
}

private struct EvidenceView: View {
    @Environment(\.dismiss) private var dismiss
    let events: [ZenEvent]

    var body: some View {
        NavigationStack {
            List {
                if events.isEmpty { Text("暂无记录") }
                ForEach(Array(events.indices.reversed()), id: \.self) { i in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(events[i].time.formatted(.iso8601.year().month().day()
                            .time(includingFractionalSeconds: true).timeZone(separator: .colon)))
                            .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        Text(events[i].message).textSelection(.enabled)
                    }
                }
            }
            .navigationTitle("实验日志")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } }
            }
        }
    }
}
