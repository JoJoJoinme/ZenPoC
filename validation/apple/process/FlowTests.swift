#if targetEnvironment(simulator)
import XCTest

// A separately installed lab application, built with all three services replaced.
// This runner cannot select a real App Store identifier.
final class FlowTests: XCTestCase {
    #if ZEN_UI_RELEASE
    private let minutes = 30
    #else
    private let minutes = 5
    #endif

    @MainActor private func open(_ initial: String, missingProtection: Bool = false) -> XCUIApplication {
        continueAfterFailure = false
        let bundle = "__LAB_BUNDLE__"
        precondition(bundle.hasPrefix("dev.zenpoc.lab.x") && bundle.hasSuffix(".ui"))
        let app = XCUIApplication(bundleIdentifier: bundle)
        app.launchArguments = ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        app.launchEnvironment = ["ZEN_LAB_CONSENT": initial]
        if missingProtection { app.launchEnvironment["ZEN_REVIEW_IGNORE_GUARD"] = "remove" }
        app.launch()
        return app
    }

    @MainActor private func visible(_ item: XCUIElement, in app: XCUIApplication) -> Bool {
        guard item.exists else { return false }
        // A SwiftUI Form can briefly expose a matching element with a
        // zero-size frame at infinity. Asking XCTest for a hit point then
        // raises a test failure, even if the next snapshot is already valid.
        let rect = item.frame
        guard !rect.isEmpty, rect.minX.isFinite, rect.minY.isFinite,
              app.frame.contains(CGPoint(x: rect.midX, y: rect.midY)) else { return false }
        return item.isHittable
    }

    @MainActor private func see(_ element: XCUIElement, in app: XCUIApplication, scroll: Bool = true) {
        _ = element.waitForExistence(timeout: 4)
        for attempt in 0..<6 {
            for _ in 0..<3 {
                if visible(element, in: app) { return }
                Thread.sleep(forTimeInterval: 0.3)
            }
            if scroll && attempt < 5 { app.swipeUp() }
        }
        XCTFail("Element has no usable frame after settling. " + app.debugDescription)
    }

    @MainActor private func stage(_ label: String, in app: XCUIApplication) {
        let tree = XCTAttachment(string: "Simulator UI fixture, no real settings.\n" + app.debugDescription)
        tree.name = "fixture-" + label
        tree.lifetime = .keepAlways
        add(tree)
        print("LAB_STAGE \(label)")
    }

    @MainActor private func configure(_ app: XCUIApplication, strict: Bool) {
        let setup = app.buttons["setup"].firstMatch
        XCTAssertTrue(setup.waitForExistence(timeout: 45))
        setup.tap()
        let protect = app.switches["strictProtection"].firstMatch
        XCTAssertTrue(protect.waitForExistence(timeout: 15))
        XCTAssertEqual(protect.value as? String, "1")
        if !strict {
            protect.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
            XCTAssertEqual(protect.value as? String, "0")
        }
    }

    @MainActor private func choose(_ item: String, in app: XCUIApplication, change: Bool = false) {
        let picker = app.buttons[change ? "修改选择" : "选择允许的 App"].firstMatch
        if !visible(picker, in: app) { app.swipeDown() }
        see(picker, in: app)
        XCTAssertTrue(picker.isEnabled)
        picker.tap()
        let fixture = app.buttons["Fixture " + item].firstMatch
        see(fixture, in: app, scroll: false)
        fixture.tap()
        XCTAssertTrue(app.buttons[item == "Clear" ? "选择允许的 App" : "修改选择"].firstMatch.waitForExistence(timeout: 10))
    }

    @MainActor private func start(_ app: XCUIApplication, strict: Bool = true, resume: Bool = false,
                                  cancelFirst: Bool = false) {
        let begin = app.buttons[resume ? "恢复剩余时段" : "开始 \(minutes) 分钟专注"].firstMatch
        see(begin, in: app)
        XCTAssertTrue(begin.isEnabled)
        begin.tap()
        let label = strict ? (resume ? "同意严格保护，继续专注" : "同意严格保护，开始专注") : "已确认，开始 \(minutes) 分钟"
        let confirm = app.buttons[label].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 15), app.debugDescription)
        if cancelFirst {
            let cancel = app.buttons["再检查一下"].firstMatch
            if cancel.exists {
                cancel.tap()
            } else {
                // iOS 27 can present this as a popover with only the
                // affirmative button. Dismiss outside its bounds.
                let backdrop = app.otherElements["PopoverDismissRegion"].firstMatch
                let sheet = app.sheets["确认开启严格保护？"].firstMatch
                XCTAssertTrue(backdrop.exists && sheet.exists)
                let location = backdrop.coordinate(withNormalizedOffset: CGVector(dx: 0.08, dy: 0.2))
                XCTAssertFalse(sheet.frame.contains(location.screenPoint))
                location.tap()
            }
            XCTAssertTrue(confirm.waitForNonExistence(timeout: 8))
            XCTAssertTrue(begin.waitForExistence(timeout: 10))
            XCTAssertTrue(begin.isEnabled)
            stage("cancel-before-commit", in: app)
            begin.tap()
            XCTAssertTrue(confirm.waitForExistence(timeout: 15))
        }
        confirm.tap()
    }

    @MainActor private func locked(_ app: XCUIApplication, token: String, strict: Bool) -> String {
        let expected = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@ AND label ENDSWITH %@", "预计 ", " 结束")).firstMatch
        XCTAssertTrue(expected.waitForExistence(timeout: 30), app.debugDescription)
        let deadline = expected.label
        XCTAssertFalse(app.buttons["setup"].exists)
        XCTAssertFalse(app.switches["strictProtection"].exists)
        XCTAssertFalse(app.buttons["叠加实验规则"].exists)
        XCTAssertFalse(app.buttons["重新设置并继续"].exists)
        XCTAssertFalse(app.buttons["提前结束"].exists)
        let protection = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "严格保护已请求")).firstMatch
        XCTAssertEqual(protection.exists, strict)
        let label = app.staticTexts["测试 " + token].firstMatch
        see(label, in: app)
        XCTAssertFalse(app.staticTexts[token == "A" ? "测试 B" : "测试 A"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["专注期间不能在 Zen 内提前结束。"].firstMatch.waitForExistence(timeout: 10))
        return deadline
    }

    // All phases intentionally use one fresh group. Every launch starts a new
    // lab process. A true iPhone test still needs to cover the system picker.
    @MainActor func testSessionFlow() {
        var app = open("approved")
        let setup = app.buttons["setup"].firstMatch
        XCTAssertTrue(setup.waitForExistence(timeout: 45))
        let hard = app.segmentedControls["focusMode"].buttons["Hard 专注"].firstMatch
        see(hard, in: app)
        hard.tap()
        see(setup, in: app)
        setup.tap()
        XCTAssertTrue(app.navigationBars["Hard 专注"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["选择允许的 App"].exists)
        let toggle = app.switches["strictProtection"].firstMatch
        see(toggle, in: app)
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertEqual(toggle.value as? String, "0")
        let hardStart = app.buttons["开始 \(minutes) 分钟专注"].firstMatch
        see(hardStart, in: app)
        XCTAssertTrue(hardStart.isEnabled)
        hardStart.tap()
        let hardConfirm = app.buttons["开始 Hard 专注"].firstMatch
        XCTAssertTrue(hardConfirm.waitForExistence(timeout: 15))
        hardConfirm.tap()
        XCTAssertTrue(app.staticTexts["Hard 专注进行中"].waitForExistence(timeout: 30))
        XCTAssertFalse(app.staticTexts["允许使用"].exists)
        XCTAssertFalse(app.buttons["setup"].exists)
        stage("hard-no-picker", in: app)
        app.terminate()
        app = open("approved")
        XCTAssertTrue(app.staticTexts["Hard 专注进行中"].waitForExistence(timeout: 40))
        stage("hard-relaunch", in: app)
        app.terminate()
        app = open("denied")
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40))
        XCTAssertFalse(app.buttons["重新设置并继续"].exists)
        stage("hard-revoked", in: app)
        app.terminate()

        app = open("approved", missingProtection: true)
        configure(app, strict: true)
        let startButton = app.buttons["开始 \(minutes) 分钟专注"].firstMatch
        see(startButton, in: app)
        XCTAssertFalse(startButton.isEnabled)
        for test in ["Category", "Web"] {
            choose(test, in: app, change: test == "Web")
            let warning = app.staticTexts["请取消整类和网站选项，仅保留具体 App。"].firstMatch
            see(warning, in: app)
            see(startButton, in: app)
            XCTAssertFalse(startButton.isEnabled)
            stage("blocked-" + test, in: app)
        }
        choose("Clear", in: app, change: true)
        see(startButton, in: app)
        XCTAssertFalse(startButton.isEnabled)
        choose("A", in: app)
        start(app, cancelFirst: true)
        let problem = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "严格专注没有开始")).firstMatch
        see(problem, in: app)
        XCTAssertFalse(app.staticTexts["允许使用"].exists)
        stage("missing-removal-protection", in: app)
        app.terminate()

        app = open("approved")
        configure(app, strict: false)
        choose("A", in: app)
        start(app, strict: false)
        _ = locked(app, token: "A", strict: false)
        stage("ordinary", in: app)
        app.terminate()
        app = open("denied")
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40))
        XCTAssertFalse(app.buttons["重新设置并继续"].exists)
        stage("ordinary-revoked", in: app)
        app.terminate()

        app = open("approved")
        configure(app, strict: true)
        choose("A", in: app)
        start(app)
        let end = locked(app, token: "A", strict: true)
        stage("strict", in: app)
        app.terminate()
        app = open("approved")
        XCTAssertEqual(locked(app, token: "A", strict: true), end)
        stage("strict-relaunch", in: app)
        app.terminate()
        app = open("denied")
        let resume = app.buttons["重新设置并继续"].firstMatch
        XCTAssertTrue(resume.waitForExistence(timeout: 40))
        XCTAssertTrue(app.staticTexts["严格专注已中断"].exists)
        XCTAssertFalse(app.staticTexts["测试 A"].exists)
        stage("strict-revoked", in: app)
        app.terminate()
        app = open("approved")
        let restart = app.buttons["重新设置并继续"].firstMatch
        XCTAssertTrue(restart.waitForExistence(timeout: 40))
        see(restart, in: app)
        restart.tap()
        XCTAssertTrue(app.navigationBars["恢复专注"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.switches["strictProtection"].exists)
        let remaining = app.buttons["恢复剩余时段"].firstMatch
        see(remaining, in: app)
        XCTAssertFalse(remaining.isEnabled)
        XCTAssertFalse(app.staticTexts["测试 A"].exists)
        stage("new-choice-required", in: app)
        choose("B", in: app)
        start(app, resume: true)
        XCTAssertEqual(locked(app, token: "B", strict: true), end)
        stage("resumed-original-end", in: app)
        app.terminate()
    }
}
#else
#error("Use a disposable simulator only")
#endif
