#if targetEnvironment(simulator)
import XCTest

// Runs against the original app entry point in a temporary project.
// No permission requests, selections, sessions or mocked app state.
final class ZenInterfaceTests: XCTestCase {
    #if ZEN_UI_RELEASE
    private let durations = [30, 60, 90, 120]
    private let internalBuild = false
    #else
    private let durations = [5, 16]
    private let internalBuild = true
    #endif

    @MainActor private func openApp(largeText: Bool = false) -> XCUIApplication {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        if largeText {
            app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXL"]
        }
        app.launch()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40), app.debugDescription)
        return app
    }

    @MainActor private func reveal(_ element: XCUIElement, in app: XCUIApplication) {
        for _ in 0..<7 {
            if element.exists && element.isHittable { return }
            app.swipeUp()
        }
        XCTAssertTrue(element.exists && element.isHittable, app.debugDescription)
    }

    @MainActor private func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor func testChannelAndNavigation() {
        let app = openApp()
        let all = [5, 16, 30, 60, 90, 120]
        for minutes in all {
            let button = app.buttons["\(minutes) 分钟"].firstMatch
            XCTAssertEqual(button.exists, durations.contains(minutes), "Unexpected option \(minutes)")
            if durations.contains(minutes) {
                button.tap()
                XCTAssertTrue(button.isSelected, "Duration \(minutes) was not selected")
            }
        }
        XCTAssertEqual(app.buttons["查看验收记录"].exists, internalBuild)
        XCTAssertFalse(app.buttons["叠加实验规则"].exists)
        app.buttons["help"].tap()
        XCTAssertTrue(app.navigationBars["使用说明"].waitForExistence(timeout: 10))
        capture("help")
        app.buttons["完成"].firstMatch.tap()
        let privacy = app.buttons["隐私政策"].firstMatch
        reveal(privacy, in: app)
        privacy.tap()
        XCTAssertTrue(app.navigationBars["隐私政策"].waitForExistence(timeout: 10))
        capture("privacy")
        app.buttons["完成"].firstMatch.tap()
        if internalBuild {
            let evidence = app.buttons["查看验收记录"]
            reveal(evidence, in: app)
            evidence.tap()
            XCTAssertTrue(app.navigationBars["验收记录"].waitForExistence(timeout: 10))
            capture("internal-evidence")
            app.buttons["完成"].firstMatch.tap()
        }
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 10))
    }

    @MainActor func testStrictAndOrdinaryBothRequireAuthorization() {
        let app = openApp()
        let minutes = durations.last!
        app.buttons["\(minutes) 分钟"].firstMatch.tap()
        app.buttons["setup"].tap()
        XCTAssertTrue(app.navigationBars["设置专注"].waitForExistence(timeout: 15))
        let toggle = app.switches["strictProtection"].firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 10), app.debugDescription)
        XCTAssertEqual(toggle.value as? String, "1", "Strict protection should be the initial choice")
        let permit = app.buttons["允许访问屏幕使用时间"].firstMatch
        XCTAssertTrue(permit.exists && permit.isEnabled)
        let chooser = app.buttons["选择允许的 App"].firstMatch
        let start = app.buttons["开始 \(minutes) 分钟专注"].firstMatch
        capture("strict-before-grant")
        XCTAssertTrue(chooser.exists && !chooser.isEnabled)
        if !start.exists { app.swipeUp() }
        XCTAssertTrue(start.exists && !start.isEnabled, app.debugDescription)
        if !toggle.isHittable { app.swipeDown() }
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertEqual(toggle.value as? String, "0")
        XCTAssertTrue(chooser.exists && !chooser.isEnabled)
        XCTAssertTrue(start.exists && !start.isEnabled)
        capture("ordinary-before-grant")
        app.buttons["返回"].firstMatch.tap()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 10))
        app.buttons["setup"].tap()
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
        XCTAssertEqual(toggle.value as? String, "1")
    }

    @MainActor func testAccessibilitySize() {
        let app = openApp(largeText: true)
        capture("large-home")
        let setup = app.buttons["setup"].firstMatch
        reveal(setup, in: app)
        setup.tap()
        XCTAssertTrue(app.navigationBars["设置专注"].waitForExistence(timeout: 10))
        let toggle = app.switches["strictProtection"].firstMatch
        reveal(toggle, in: app)
        capture("large-protection")
        let permit = app.buttons["允许访问屏幕使用时间"].firstMatch
        reveal(permit, in: app)
        XCTAssertTrue(permit.isEnabled)
        capture("large-permission")
        app.buttons["返回"].firstMatch.tap()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 10))
    }
}
#else
#error("Use a disposable simulator for these UI tests")
#endif
