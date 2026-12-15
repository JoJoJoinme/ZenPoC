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

    @MainActor func testHardNeedsAuthorizationButNoAppSelection() {
        let app = openApp()
        let mode = app.segmentedControls["focusMode"].firstMatch
        let hard = mode.buttons["Hard 专注"].firstMatch
        reveal(hard, in: app)
        XCTAssertTrue(mode.buttons["自选 App"].firstMatch.isSelected)
        hard.tap()
        XCTAssertTrue(hard.isSelected)
        let setup = app.buttons["setup"].firstMatch
        reveal(setup, in: app)
        XCTAssertEqual(setup.label, "设置 Hard 专注")
        setup.tap()
        XCTAssertTrue(app.navigationBars["Hard 专注"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["选择允许的 App"].exists)
        XCTAssertTrue(app.buttons["允许访问屏幕使用时间"].firstMatch.isEnabled)
        let start = app.buttons["开始 \(durations[0]) 分钟专注"].firstMatch
        if !start.exists { app.swipeUp() }
        XCTAssertTrue(start.exists && !start.isEnabled)
        capture("hard-before-grant")
        app.buttons["返回"].firstMatch.tap()
        let custom = mode.buttons["自选 App"].firstMatch
        XCTAssertTrue(custom.waitForExistence(timeout: 10))
        custom.tap()
        XCTAssertEqual(setup.label, "设置允许的 App")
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

// Fresh CoreSimulator only. Verify the full app-specific text and actions
// before each interaction. Never handle a password or tap a keypad.
final class ZenPermissionTests: XCTestCase {
    @MainActor private func record(_ step: String, _ app: XCUIApplication, _ system: XCUIApplication) {
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        let tree = XCTAttachment(string: app.debugDescription + "\n" + system.debugDescription)
        for (label, attachment) in [("screen", shot), ("tree", tree)] {
            attachment.name = "\(step)-\(label)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
    }

    private func normalized(_ value: String) -> String {
        value.replacingOccurrences(of: "“", with: "\"")
            .replacingOccurrences(of: "”", with: "\"")
            .replacingOccurrences(of: "’", with: "'")
            .split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    @MainActor private func prompt(in owner: XCUIApplication, action: String) -> XCUIElement? {
        guard ["Don't Allow", "Continue", "Allow with Passcode"].contains(action),
              owner.state != .notRunning else { return nil }
        let scopes = owner.alerts.allElementsBoundByIndex + owner.sheets.allElementsBoundByIndex
            + owner.windows.allElementsBoundByIndex
        for scope in scopes {
            let buttons = scope.buttons.allElementsBoundByIndex
            let expected = action == "Allow with Passcode" ? action : "Continue"
            let eligible = buttons.filter { normalized($0.label) == action && $0.isHittable }
            guard eligible.count == 1, buttons.contains(where: { normalized($0.label) == expected && $0.isHittable }),
                  buttons.contains(where: { normalized($0.label) == "Don't Allow" && $0.isHittable }) else { continue }
            let words = ([scope.label] + scope.staticTexts.allElementsBoundByIndex.map(\.label))
                .map(normalized).joined(separator: " ")
            if expected == "Continue" {
                if words.contains("\"Zen 专注\" Would Like to Access Screen Time"),
                   words.contains("Providing \"Zen 专注\" access to Screen Time may allow it to see your activity data, restrict content, and limit the usage of apps and websites.") {
                    return eligible[0]
                }
            } else if words.contains("Allow Access to Screen Time"),
                      words.contains("Providing \"Zen 专注\" access to Screen Time allows it to see your activity data") {
                return eligible[0]
            }
        }
        return nil
    }

    // A separate control for simulators where the request stays pending.
    // This result cannot stand in for the refusal or approval test.
    @MainActor func testUnansweredRequest() {
        continueAfterFailure = false
        let app = XCUIApplication()
        let system = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        app.launch()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40))
        app.buttons["setup"].tap()
        let request = app.buttons["允许访问屏幕使用时间"].firstMatch
        let waiting = app.buttons["正在确认权限…"].firstMatch
        let help = app.staticTexts["permissionWaitHelp"].firstMatch
        XCTAssertTrue(request.waitForExistence(timeout: 15) && request.isEnabled)
        XCTAssertFalse(help.exists)
        request.tap()
        XCTAssertTrue(waiting.waitForExistence(timeout: 8))
        XCTAssertFalse(waiting.isEnabled)
        let appeared = help.waitForExistence(timeout: 35)
        record("pending-request", app, system)
        // Tapping or swiping under an alert invokes XCTest's default
        // interruption handler, which can select Continue unexpectedly.
        guard !system.alerts.firstMatch.exists && !app.alerts.firstMatch.exists else {
            XCTFail("An alert has arrived. Stop the no-dialog test and use a separate consent experiment.")
            return
        }
        XCTAssertTrue(appeared && help.label.contains("重新打开 Zen"))
        XCTAssertTrue(waiting.exists && !waiting.isEnabled)
        let chooser = app.buttons["选择允许的 App"].firstMatch
        if !chooser.exists { app.swipeUp() }
        XCTAssertTrue(chooser.exists && !chooser.isEnabled)
        let start = app.buttons["开始 30 分钟专注"].firstMatch
        if !start.exists { app.swipeUp() }
        XCTAssertTrue(start.exists && !start.isEnabled)
        app.buttons["返回"].firstMatch.tap()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 10))
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40))
        app.buttons["setup"].tap()
        XCTAssertTrue(request.waitForExistence(timeout: 20) && request.isEnabled)
        XCTAssertFalse(waiting.exists)
        XCTAssertFalse(help.exists)
        XCTAssertTrue(chooser.exists && !chooser.isEnabled)
        record("fresh-launch-permission-available", app, system)
    }

    // This test observes how far the real permission flow gets. It deliberately
    // fails unless the picker becomes usable, even if the second dialog appeared.
    @MainActor func testRequestAndCheckApproval() {
        continueAfterFailure = false
        let app = XCUIApplication()
        let system = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        app.launch()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40))
        app.buttons["setup"].tap()
        let request = app.buttons["允许访问屏幕使用时间"].firstMatch
        XCTAssertTrue(request.waitForExistence(timeout: 15) && request.isEnabled)
        request.tap()
        Thread.sleep(forTimeInterval: 14)
        record("requested", app, system)
        let granted = app.staticTexts["已允许访问屏幕使用时间"].firstMatch
        let chooser = app.buttons["选择允许的 App"].firstMatch
        for (index, action) in ["Continue", "Allow with Passcode"].enumerated() {
            let deadline = Date().addingTimeInterval(index == 0 ? 235 : 65)
            var tapped = false
            repeat {
                if granted.exists && chooser.exists && chooser.isEnabled { break }
                if let button = prompt(in: system, action: action) ?? prompt(in: app, action: action) {
                    record("identified-\(index)", app, system)
                    XCTAssertTrue(button.exists && button.isHittable)
                    button.tap()
                    print("ZEN_VERIFIED_ACTION \(action)")
                    tapped = true
                    Thread.sleep(forTimeInterval: 4)
                    record("response-\(index)", app, system)
                    break
                }
                Thread.sleep(forTimeInterval: 1.5)
            } while Date() < deadline
            if !tapped { break }
        }
        _ = granted.waitForExistence(timeout: 20)
        record("observation-ended", app, system)
        XCTAssertTrue(granted.exists && chooser.exists && chooser.isEnabled,
                      "No verified approval. Stop before any credential entry.")
    }

    @MainActor func testScreenTimeDenial() {
        continueAfterFailure = false
        let app = XCUIApplication()
        let system = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        app.launch()
        XCTAssertTrue(app.buttons["setup"].waitForExistence(timeout: 40))
        app.buttons["setup"].tap()
        let request = app.buttons["允许访问屏幕使用时间"].firstMatch
        XCTAssertTrue(request.waitForExistence(timeout: 15))
        XCTAssertTrue(request.isEnabled)
        request.tap()
        Thread.sleep(forTimeInterval: 14)
        record("request-sent", app, system)
        // A real consent alert first surfaced after more than a minute
        // in the independent approval case. Give a cold device more time.
        let deadline = Date().addingTimeInterval(330)
        let waiting = app.buttons["正在确认权限…"].firstMatch
        repeat {
            // Allow the system to present the alert before querying its
            // entire hierarchy. A failed request isn't an explicit refusal.
            let cont = system.buttons["Continue"].firstMatch
            let visible = cont.waitForExistence(timeout: 7) || app.buttons["Continue"].firstMatch.exists
            if !visible && !waiting.exists && request.exists && request.isEnabled {
                record("returned-without-refusal", app, system)
                XCTFail("The request completed without a verified refusal")
                return
            }
            if visible, let button = prompt(in: system, action: "Don't Allow") ?? prompt(in: app, action: "Don't Allow") {
                record("before-denial", app, system)
                XCTAssertTrue(button.exists && button.isHittable)
                button.tap()
                print("ZEN_VERIFIED_ACTION Don't Allow")
                let returned = request.waitForExistence(timeout: 55)
                record("after-denial", app, system)
                XCTAssertTrue(returned && request.isEnabled)
                let reason = NSPredicate(format: "label BEGINSWITH %@ OR label BEGINSWITH %@", "权限已关闭", "未能确认权限")
                XCTAssertTrue(app.staticTexts.matching(reason).firstMatch.waitForExistence(timeout: 10))
                let chooser = app.buttons["选择允许的 App"].firstMatch
                let start = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@ AND label ENDSWITH %@", "开始 ", "分钟专注")).firstMatch
                XCTAssertTrue(chooser.exists && !chooser.isEnabled)
                for _ in 0..<4 where !start.exists { app.swipeUp() }
                XCTAssertTrue(start.waitForExistence(timeout: 4) && !start.isEnabled)
                record("still-disabled", app, system)
                return
            }
            Thread.sleep(forTimeInterval: 1.5)
        } while Date() < deadline
        record("no-verified-dialog", app, system)
        XCTFail("No verified Zen Screen Time dialog appeared. No system UI was tapped.")
    }
}
#else
#error("Use a disposable simulator for these UI tests")
#endif
