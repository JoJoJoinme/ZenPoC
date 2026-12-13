import FamilyControls
import ManagedSettings
import SwiftUI

@main
struct ZenApp: App {
    #if targetEnvironment(simulator)
    init() { SimulatorChecks.recordWindowsIfRequested() }
    #endif

    var body: some Scene {
        WindowGroup { SessionView() }
    }
}

private enum Panel: String, Identifiable {
    case start, resume, help, privacy
    #if DEBUG
    case overlap
    #endif
    #if DEBUG || ZEN_ACCEPTANCE
    case evidence
    #endif
    var id: Self { self }
}

private enum FocusDuration {
    #if DEBUG
    static let options = [30, 60, 180, 300, 960, 1800, 3600, 5400, 7200]
    static let initial = 300
    #elseif ZEN_ACCEPTANCE
    static let options = [300, 960]
    static let initial = 300
    #else
    static let options = [1800, 3600, 5400, 7200]
    static let initial = 1800
    #endif

    static func label(_ seconds: Int) -> String {
        seconds < 60 ? "\(seconds) 秒" : "\(seconds / 60) 分钟"
    }
}

private enum ZenColor {
    static let sky = Color(red: 0.21, green: 0.21, blue: 0.41)
    static let lake = Color(red: 0.085, green: 0.09, blue: 0.19)
    static let moon = Color(red: 1.0, green: 0.96, blue: 0.84)
    static let mist = Color(red: 0.82, green: 0.83, blue: 0.96)
}

// The system may leave a request pending without presenting a visible sheet.
// Keep the user's way back, and never interpret a timeout as a grant or denial.
private struct ScreenTimeRequest: View {
    @ObservedObject var model: SessionModel
    let title: String
    @State private var delayed = false

    var body: some View {
        Button(model.requestingAccess ? "正在确认权限…" : title) {
            Task { await model.requestAccess() }
        }
        .disabled(model.requestingAccess || model.busy)
        .task(id: model.requestingAccess) {
            delayed = false
            guard model.requestingAccess else { return }
            do {
                try await Task.sleep(nanoseconds: 12_000_000_000)
                guard !Task.isCancelled, model.requestingAccess else { return }
                delayed = true
            } catch { return }
        }
        if delayed && model.requestingAccess {
            Text("还在等待 iOS 确认。若没出现系统提示，请检查 iPhone 是否设有解锁密码，并在「设置」中查看屏幕时间。仍无响应时，请关闭并重新打开 Zen 再试。")
                .font(.callout)
                .accessibilityIdentifier("permissionWaitHelp")
        }
    }
}

private struct ScreenTimePasscodeHelp: View {
    var body: some View {
        Text("在 iOS 27 的「设置 → 屏幕时间 → 密码与管理」中锁定屏幕时间设置。请自行保管密码，保留恢复方式。")
        Text("这可以为部分修改增加验证。Zen 无法设置或读取密码，也无法确保撤权入口会要求密码。")
        Link("查看 Apple 的设置步骤", destination: URL(string: "https://support.apple.com/zh-cn/guide/iphone/create-change-remove-a-screen-time-passcode-iph272b4c4bd/ios")!)
    }
}

// The same crescent and ink colours as the app icon. All content, including
// the timer, remains readable with Reduce Motion and large text sizes.
private struct NightSky: View {
    var body: some View {
        ZStack {
            LinearGradient(colors: [ZenColor.sky, ZenColor.lake], startPoint: .top, endPoint: .bottom)
            Canvas { context, size in
                let w = size.width, h = size.height
                for i in 1...44 {
                    let x = CGFloat((i * 73 + i * i * 11) % 101) / 101 * w
                    let y = CGFloat((i * 41 + i * i * 7) % 103) / 103 * h * 0.61
                    let d = CGFloat(i % 3 + 1) * 0.82
                    context.fill(Path(ellipseIn: CGRect(x: x, y: y, width: d, height: d)),
                                 with: .color(ZenColor.moon.opacity(i % 5 == 0 ? 0.78 : 0.32)))
                }
                for i in 0..<3 {
                    let y = h * (0.47 + CGFloat(i) * 0.049)
                    var ridge = Path()
                    ridge.move(to: CGPoint(x: 0, y: y))
                    ridge.addCurve(to: CGPoint(x: w, y: y - h * 0.055),
                                   control1: CGPoint(x: w * 0.38, y: y + (i == 1 ? -0.15 : 0.09) * h),
                                   control2: CGPoint(x: w * 0.73, y: y + (i == 1 ? 0.12 : -0.07) * h))
                    ridge.addLine(to: CGPoint(x: w, y: h))
                    ridge.addLine(to: CGPoint(x: 0, y: h))
                    ridge.closeSubpath()
                    context.fill(ridge, with: .linearGradient(
                        Gradient(colors: [ZenColor.mist.opacity(0.08), ZenColor.lake.opacity(0.65)]),
                        startPoint: CGPoint(x: 0, y: y - h * 0.1), endPoint: CGPoint(x: 0, y: h * 0.72)))
                }
            }
        }
        .accessibilityHidden(true)
        .ignoresSafeArea()
    }
}

private struct FocusDial: View {
    let seconds: Int
    let progress: Double
    let caption: String

    var body: some View {
        ZStack {
            Circle().stroke(.white.opacity(0.14), lineWidth: 3)
            Circle().trim(from: 0, to: min(1, max(0, progress)))
                .stroke(ZenColor.moon, style: StrokeStyle(lineWidth: 3, lineCap: .round))
                .rotationEffect(.degrees(-90))
            VStack(spacing: 10) {
                Image(systemName: "moon.stars.fill").font(.title2).foregroundStyle(ZenColor.moon)
                Text(String(format: "%02d:%02d", seconds / 60, seconds % 60))
                    .font(.system(size: 49, weight: .medium, design: .rounded).monospacedDigit())
                    .minimumScaleFactor(0.5).lineLimit(1)
                Text(caption).font(.subheadline).foregroundStyle(ZenColor.mist).lineLimit(2)
            }
            .padding(.horizontal, 22)
        }
        .frame(maxWidth: 234)
        .aspectRatio(1, contentMode: .fit)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(caption)，\(seconds / 60) 分 \(seconds % 60) 秒")
    }
}

private struct MoonButton: ButtonStyle {
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.headline)
            .frame(maxWidth: .infinity, minHeight: 54)
            .foregroundStyle(ZenColor.lake)
            .background(ZenColor.moon, in: RoundedRectangle(cornerRadius: 17, style: .continuous))
            .opacity(!enabled ? 0.45 : (configuration.isPressed ? 0.78 : 1))
    }
}

private struct SessionView: View {
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.dynamicTypeSize) private var typeSize
    @ObservedObject private var authorization = AuthorizationCenter.shared
    @StateObject private var model = SessionModel()
    @State private var panel: Panel?
    @State private var seconds = FocusDuration.initial

    var body: some View {
        ZStack {
            NightSky()
            ScrollView {
                VStack(spacing: 26) {
                    HStack {
                        Text("Zen 专注").font(.title2.bold()).accessibilityAddTraits(.isHeader)
                        Spacer()
                        Button { panel = .help } label: {
                            Label("使用说明", systemImage: "questionmark.circle").font(.subheadline)
                                .frame(minHeight: 44)
                        }
                        .accessibilityIdentifier("help")
                    }
                    if model.readError != nil {
                        recovery("暂时无法读取专注状态。请解锁 iPhone 后重试。")
                    } else if let state = model.snapshot {
                        if state.isReady {
                            ready(state)
                        } else if state.phase == .locked && !state.sessions.isEmpty {
                            locked(state)
                        } else if state.phase == .interrupted, let timer = state.interrupted {
                            interrupted(timer)
                        } else {
                            recovery("正在核对系统限制与结束时间。到期后仍无法打开 App 时，请重试。")
                        }
                    } else {
                        ProgressView("正在读取专注状态").tint(ZenColor.moon)
                    }
                    Button("隐私政策") { panel = .privacy }
                        .font(.footnote).foregroundStyle(ZenColor.mist).frame(minHeight: 44)
                    #if DEBUG || ZEN_ACCEPTANCE
                    Button("查看验收记录") { panel = .evidence }
                    #endif
                }
                .padding(.horizontal, 26).padding(.top, 10).padding(.bottom, 28)
                .frame(maxWidth: 510)
                .frame(maxWidth: .infinity)
            }
        }
        .foregroundStyle(.white)
        .tint(ZenColor.moon)
        .preferredColorScheme(.dark)
        .sheet(item: $panel) { item in
            Group {
                switch item {
                case .start: RuleEditor(model: model, seconds: seconds, isOverlap: false)
                case .resume:
                    if let timer = model.snapshot?.interrupted {
                        RuleEditor(model: model, seconds: seconds, isOverlap: false, resume: timer)
                    } else {
                        VStack(spacing: 18) {
                            Text("请返回首页核对当前专注状态。")
                            Button("返回首页") { panel = nil }
                        }.padding()
                    }
                case .help: HelpView(model: model, privacyOnly: false)
                case .privacy: HelpView(model: model, privacyOnly: true)
                #if DEBUG
                case .overlap: RuleEditor(model: model, seconds: seconds, isOverlap: true)
                #endif
                #if DEBUG || ZEN_ACCEPTANCE
                case .evidence: EvidenceView(model: model)
                #endif
                }
            }
            .tint(.indigo)
            .preferredColorScheme(nil)
        }
        .onChange(of: authorization.authorizationStatus) { status in
            model.authorizationChanged(status)
            Task { await model.read(foregroundEntry: true, revoked: status == .denied) }
        }
        .task(id: scenePhase) {
            guard scenePhase == .active else { return }
            var entering = true
            while !Task.isCancelled {
                await model.read(foregroundEntry: entering, revoked: authorization.authorizationStatus == .denied)
                entering = false
                #if targetEnvironment(simulator)
                presentScreenshotDestinationIfRequested()
                #endif
                do { try await Task.sleep(nanoseconds: 2_000_000_000) }
                catch { break }
            }
        }
    }

    #if targetEnvironment(simulator)
    // Navigate to real, publicly reachable screens on the simulator only.
    // No simulated authorizations, timers, app tokens or policy data.
    @State private var visitedDestination = false
    private func presentScreenshotDestinationIfRequested() {
        guard !visitedDestination, model.snapshot?.isReady == true else { return }
        visitedDestination = true
        let arguments = CommandLine.arguments
        if arguments.contains("--show-setup") { panel = .start }
        if arguments.contains("--show-help") { panel = .help }
    }
    #endif

    @ViewBuilder private func ready(_ state: ZenSnapshot) -> some View {
        FocusDial(seconds: seconds, progress: 1, caption: "专注时长")
            .padding(.vertical, 14)
        if state.phase == .failedSafe {
            Text("上一次专注因权限或系统状态变化而中断。请核对需要使用的 App 后再开始。")
                .font(.callout).foregroundStyle(ZenColor.moon)
        } else if state.phase == .unlocked {
            Label("上一次专注已结束", systemImage: "checkmark.circle")
        }
        let columns = typeSize.isAccessibilitySize ? 2 : min(4, FocusDuration.options.count)
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 9), count: columns), spacing: 12) {
            ForEach(FocusDuration.options, id: \.self) { item in
                Button { seconds = item } label: {
                    Text(FocusDuration.label(item)).font(.subheadline.weight(.medium))
                        .minimumScaleFactor(0.75).lineLimit(2)
                        .padding(.horizontal, 2).frame(maxWidth: .infinity, minHeight: 47)
                        .background(.white.opacity(seconds == item ? 0.17 : 0.055), in: Capsule())
                        .overlay(Capsule().stroke(seconds == item ? ZenColor.moon : .clear, lineWidth: 1.5))
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(seconds == item ? .isSelected : [])
            }
        }
        VStack(alignment: .leading, spacing: 14) {
            information("checkmark.circle", "选好需要的 App，其余受支持的 App 将暂时受限。")
            information("lock", "开始后，Zen 内不能提前结束。到期由系统恢复，延迟时可手动核对。")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        Button("设置允许的 App") { panel = .start }
            .buttonStyle(MoonButton()).disabled(model.busy).accessibilityIdentifier("setup")
    }

    private func information(_ icon: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).frame(width: 20).foregroundStyle(ZenColor.moon).accessibilityHidden(true)
            Text(text).lineSpacing(3).fixedSize(horizontal: false, vertical: true)
        }
        .font(.callout).foregroundStyle(ZenColor.mist)
    }

    @ViewBuilder private func interrupted(_ timer: ZenSession) -> some View {
        Text("严格专注已中断").font(.title2.bold())
        TimelineView(.periodic(from: .now, by: 1)) { clock in
            let remaining = timer.timing(at: clock.date).remaining
            let total = max(1, timer.endTime.timeIntervalSince(timer.startTime))
            FocusDial(seconds: Int(ceil(remaining)), progress: remaining / total, caption: "原计划剩余")
        }
        VStack(alignment: .leading, spacing: 14) {
            information("exclamationmark.triangle", "已检测到撤权。Zen 已停止施加限制，旧的 App 选择已清除。")
            information("clock", "原定 \(timer.endTime.formatted(date: .omitted, time: .standard)) 结束。重新授权并选择 App 后可继续，不会重新计满整段。")
        }
        if timer.timing().remaining >= 30 {
            Button("重新设置并继续") { panel = .resume }
                .buttonStyle(MoonButton()).disabled(model.busy)
        } else {
            Text("剩余不足 30 秒，不再重新限制。结束后可开始新的专注。")
                .font(.callout).foregroundStyle(ZenColor.mist)
        }
    }

    @ViewBuilder private func locked(_ state: ZenSnapshot) -> some View {
        ForEach(state.sessions.sorted { $0.endTime < $1.endTime }) { session in
            TimelineView(.periodic(from: .now, by: 1)) { clock in
                let remaining = session.timing(at: clock.date).remaining
                let total = max(1, session.endTime.timeIntervalSince(session.startTime))
                let seconds = min(Int(total), Int(ceil(remaining)))
                FocusDial(seconds: seconds, progress: remaining / total, caption: seconds == 0 ? "正在恢复" : "剩余时间")
            }
            Text("预计 \(session.endTime.formatted(date: .omitted, time: .standard)) 结束")
                .font(.headline)
        }
        if !authorization.authorizationStatus.permitsZenSessions {
            Text("尚未确认屏幕使用时间权限，实际限制可能有变化。").font(.callout)
            accessButton
            if let message = model.authorizationError { Text(message).font(.callout) }
        }
        VStack(alignment: .leading, spacing: 14) {
            if state.sessions.contains(where: \.isStrict) {
                information("shield.lefthalf.filled", "严格保护已请求。删除 App 和手动调时可能暂时不可用。")
            }
            Text("允许使用").font(.headline)
            let exceptions = ZenPolicy.allowedApplications(state.sessions.map(\.allowedApplications)) ?? []
            ForEach(Array(exceptions), id: \.self) { token in Label(token) }
            information("lock", "专注期间不能在 Zen 内提前结束。")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(20)
        .background(.white.opacity(0.07), in: RoundedRectangle(cornerRadius: 22))
        #if DEBUG
        if state.sessions.count < 8 {
            Button("叠加实验规则") { panel = .overlap }
                .disabled(model.busy || !authorization.authorizationStatus.permitsZenSessions)
        }
        #endif
    }

    private var accessButton: some View {
        ScreenTimeRequest(model: model, title: "确认屏幕使用时间权限")
    }

    @ViewBuilder private func recovery(_ explanation: String) -> some View {
        Image(systemName: "clock.arrow.circlepath").font(.largeTitle).foregroundStyle(ZenColor.moon)
        Text(explanation).multilineTextAlignment(.center)
        Button("重新核对") { Task { await model.recover() } }
            .buttonStyle(MoonButton()).disabled(model.busy)
        if model.snapshot?.sessions.isEmpty == false && !authorization.authorizationStatus.permitsZenSessions {
            accessButton
        }
        Text("如果已过结束时间且仍无法恢复，请查看「使用说明」中的恢复步骤。")
            .font(.callout).foregroundStyle(ZenColor.mist)
    }
}

private struct RuleEditor: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var model: SessionModel
    let seconds: Int
    let isOverlap: Bool
    var resume: ZenSession? = nil
    @ObservedObject private var authorization = AuthorizationCenter.shared
    @State private var selection = FamilyActivitySelection()
    @State private var showPicker = false
    @State private var confirm = false
    @State private var errorMessage: String?
    @State private var starting = false
    @State private var strict = true

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if let resume {
                        LabeledContent("仍按原定时间结束", value: resume.endTime.formatted(date: .omitted, time: .standard))
                    } else {
                        LabeledContent("专注时长", value: FocusDuration.label(seconds))
                    }
                    Label("开始后，Zen 内不能提前结束。", systemImage: "lock")
                }
                Section {
                    if resume == nil {
                        Toggle("严格保护", isOn: $strict)
                            .accessibilityIdentifier("strictProtection")
                    } else {
                        Label("继续严格保护", systemImage: "shield.lefthalf.filled")
                    }
                    if useStrict {
                        Text("本次会请求禁止删除这台 iPhone 上的所有 App，并要求自动设置日期与时间。结束时一并解除 Zen 的设置。")
                            .font(.callout)
                        DisclosureGroup("怎样减少随手撤权？") {
                            ScreenTimePasscodeHelp().font(.callout)
                        }
                    }
                } footer: {
                    if useStrict {
                        Text("实际效果由 iOS 决定。机主仍可在系统设置中撤权。")
                    } else {
                        Text("仅限制其他受支持的 App，不请求防删除或自动校时。")
                    }
                }
                Section {
                    if authorization.authorizationStatus.permitsZenSessions {
                        Label("已允许访问屏幕使用时间", systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.green)
                    } else {
                        ScreenTimeRequest(model: model, title: "允许访问屏幕使用时间")
                        if authorization.authorizationStatus == .denied {
                            Text("权限已关闭。请在 iPhone「设置」的「屏幕使用时间」中重新允许 Zen，然后重新选择 App。")
                        }
                        if let message = model.authorizationError { Text(message).foregroundStyle(.secondary) }
                    }
                } header: {
                    Text("屏幕使用时间")
                } footer: {
                    Text("Zen 使用 Apple 的系统权限来限制其他 App。选择与计时保存在本机，无需注册账号。")
                }
                Section {
                    Button(selection.applicationTokens.isEmpty ? "选择允许的 App" : "修改选择") {
                        errorMessage = nil
                        showPicker = true
                    }
                    .disabled(!authorization.authorizationStatus.permitsZenSessions || model.busy)
                    ForEach(Array(selection.applicationTokens), id: \.self) { token in Label(token) }
                    if let issue = selectionIssue { Text(issue).foregroundStyle(.red) }
                } header: {
                    Text("保留需要的 App")
                } footer: {
                    Text("展开分类，点选 1 到 50 个具体 App。请核对通话、信息、地图等需要的功能。部分系统 App 由 iOS 管理，可能无法选择。")
                }
                Section {
                    Button { confirm = true } label: {
                        if starting {
                            ProgressView("正在确认到期恢复和屏蔽设置…")
                        } else {
                            Text(startLabel).fontWeight(.semibold)
                        }
                    }
                    .disabled(!canStart)
                    if let message = errorMessage { Text(message).foregroundStyle(.red) }
                    if model.readError != nil || model.snapshot?.phase == .recovering {
                        Text("请先返回首页核对专注状态。")
                    }
                } footer: {
                    if isOverlap { Text("重叠时只保留两次选择中共同的 App。") }
                    #if DEBUG || ZEN_ACCEPTANCE
                    if resume == nil && seconds < 900 { Text("短时试验使用已开始的监控区间，请与 16 分钟组对照。") }
                    #endif
                }
            }
            .disabled(starting)
            .navigationTitle(resume == nil ? "设置专注" : "恢复专注")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("返回") { dismiss() }.disabled(starting)
                }
            }
            .familyActivityPicker(isPresented: $showPicker, selection: $selection)
            .onChange(of: authorization.authorizationStatus) { status in
                guard !status.permitsZenSessions else { return }
                confirm = false
                showPicker = false
                selection = FamilyActivitySelection()
                errorMessage = nil
            }
            .confirmationDialog(useStrict ? "确认开启严格保护？" : "已确认需要使用的 App 吗？",
                                isPresented: $confirm, titleVisibility: .visible) {
                Button(confirmLabel) { begin() }
                Button("再检查一下", role: .cancel) {}
            } message: {
                Text(confirmation)
            }
        }
        .interactiveDismissDisabled(starting)
    }

    private var useStrict: Bool { resume != nil || strict }
    private var startLabel: String {
        resume == nil ? "开始 \(FocusDuration.label(seconds))专注" : "恢复剩余时段"
    }
    private var confirmLabel: String {
        useStrict ? "同意严格保护，\(resume == nil ? "开始" : "继续")专注" : "已确认，开始 \(FocusDuration.label(seconds))"
    }
    private var confirmation: String {
        let change = useStrict ? "请求禁止删除所有 App 和手动调整日期与时间。个人授权仍可撤回。" : ""
        let length = resume.map { "继续到原定 \($0.endTime.formatted(date: .omitted, time: .standard))。" } ??
            "时长 \(FocusDuration.label(seconds))。"
        return "\(length)\(change)已选 \(selection.applicationTokens.count) 个 App。请核对通信和出行功能。开始后无法在 Zen 内提前结束。"
    }

    private var canStart: Bool {
        let ready: Bool
        if let resume {
            ready = model.snapshot?.phase == .interrupted &&
                model.snapshot?.interrupted?.id == resume.id && resume.timing().remaining >= 30
        } else {
            ready = isOverlap ? model.snapshot?.phase == .locked : model.snapshot?.isReady == true
        }
        return ready && !starting && !model.busy && !model.requestingAccess &&
            !selection.applicationTokens.isEmpty && selectionIssue == nil &&
            authorization.authorizationStatus.permitsZenSessions
    }

    private var selectionIssue: String? {
        if !selection.categoryTokens.isEmpty || !selection.webDomainTokens.isEmpty {
            return "请取消整类和网站选项，仅保留具体 App。"
        }
        return selection.applicationTokens.count > 50 ? "最多可选择 50 个 App。" : nil
    }

    private func begin() {
        guard canStart else { return }
        let tokens = selection.applicationTokens
        starting = true
        errorMessage = nil
        Task {
            defer { starting = false }
            do {
                try await model.start(seconds: seconds, exceptions: tokens, strict: useStrict, resuming: resume?.id)
                dismiss()
            } catch {
                errorMessage = (error as? ZenError)?.message ?? "未能开始专注，请返回首页核对状态。"
            }
        }
    }
}

private struct HelpView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var model: SessionModel
    let privacyOnly: Bool
    @State private var confirmDelete = false
    @State private var deleteStatus: String?

    var body: some View {
        NavigationStack {
            List {
                if !privacyOnly {
                    Section("开始专注") {
                        Label("选择时长，进入「设置允许的 App」。", systemImage: "timer")
                        Label("允许访问屏幕使用时间。展开分类，逐个选择要保留的 App。", systemImage: "checkmark.circle")
                        Label("确认必要功能可用后开始。Zen 内没有提前结束按钮。", systemImage: "lock")
                    }
                    Section("严格保护和撤权") {
                        Text("严格保护会请求暂时禁止删除所有 App、启用自动日期与时间。实际执行由系统决定。只想限制 App 时，请在开始前关闭严格保护。")
                        ScreenTimePasscodeHelp()
                        Text("确认撤权后，严格专注会中断。原计划结束前，重新授权、重新选择 App 并确认后可继续剩余时段。未恢复期间不受 Zen 限制。")
                    }
                    Section("到期仍无法打开 App") {
                        Text("1. 在屏蔽页点「核对结束时间」，再打开受限的 App。")
                        Text("2. 打开 Zen 并稍候。若出现「重新核对」，请点它。其他屏幕使用时间规则可能仍然生效。")
                        Text("3. 如需紧急恢复，可到 iPhone「设置」的「屏幕使用时间」关闭 Zen 的访问权限。再次授权后请重新选择 App。")
                    }
                    Section("系统限制") {
                        Text("设备重启后请完成首次解锁。系统若保留规则，专注会沿用原定结束时间。重启可能中断限制，锁屏或调度可能延迟恢复。删除 Zen 或改快时间也可能提前结束。")
                        Text("限制仅针对系统支持的 App。Zen 不单独过滤网站。请避免在需要关键通信或导航时首次尝试。")
                    }
                }
                Section("隐私政策") {
                    Text("Zen 不要求注册，不含广告、追踪或第三方分析服务。Zen 不向开发者上传你选择的 App、专注时段或使用记录。")
                    Text("为执行专注和到期恢复，Zen 及相关扩展在本机共享系统提供的 App 标识、时间和状态。结束并完成清理后移除本次选择。")
                    Text("严格专注中撤权时，检测后会移除原选择。仅在本机保留不含 App 选择的中断计时，恢复或到期核对后移除。")
                    Text("本地诊断记录最多 256 条，包含时间、随机会话编号和处理结果。新记录会替换旧记录。清除记录不会提前结束专注。")
                    Button("清除本机诊断记录", role: .destructive) { confirmDelete = true }
                        .disabled(model.busy)
                    if let status = deleteStatus { Text(status).font(.footnote) }
                    Text("你可在系统设置中撤回授权。删除 App 会移除其本地数据。打开下方网页将访问 GitHub，提交公开反馈时请勿附上私人信息。")
                    Link("在线隐私政策", destination: URL(string: "https://github.com/JoJoJoinme/ZenPoC/blob/master/PRIVACY.md")!)
                    Link("帮助与联系方式", destination: URL(string: "https://github.com/JoJoJoinme/ZenPoC/blob/master/SUPPORT.md")!)
                }
            }
            .navigationTitle(privacyOnly ? "隐私政策" : "使用说明")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } }
            }
            .confirmationDialog("清除本机诊断记录？", isPresented: $confirmDelete) {
                Button("清除记录", role: .destructive) {
                    Task {
                        do {
                            try await model.eraseHistory()
                            deleteStatus = "已清除旧记录。后续专注操作会生成新的记录。"
                        } catch {
                            deleteStatus = "清除失败，请稍后重试。"
                        }
                    }
                }
                Button("取消", role: .cancel) {}
            }
        }
    }
}

#if DEBUG || ZEN_ACCEPTANCE
private struct EvidenceView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var model: SessionModel

    var body: some View {
        let events = model.snapshot?.events ?? []
        NavigationStack {
            List {
                Section("最近一次专注") {
                    Text(model.snapshot?.expirySummary ?? "暂时无法读取本机记录。")
                        .font(.headline)
                    Text("这里只显示代码何时核对到期。请另测受限 App、删除、卸载和调时入口的实际恢复时间。")
                    Text("重启后若先开 Zen，或点过屏蔽页才恢复，请单独记录。")
                        .foregroundStyle(.secondary)
                }
                Section {
                    DisclosureGroup("本机详细记录") {
                        if events.isEmpty { Text("暂无记录") }
                        ForEach(Array(events.indices.reversed()), id: \.self) { index in
                            let event = events[index]
                            VStack(alignment: .leading, spacing: 4) {
                                Text(event.time.formatted(.iso8601.year().month().day()
                                    .time(includingFractionalSeconds: true).timeZone(separator: .colon)))
                                    .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                                Text(event.message).textSelection(.enabled)
                            }
                        }
                    }
                } footer: {
                    Text("记录只保存在本机，包含具体时间和随机编号。反馈问题时请收起详细记录。")
                }
            }
            .navigationTitle("验收记录")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } }
            }
        }
    }
}
#endif
