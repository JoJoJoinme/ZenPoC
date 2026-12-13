#if targetEnvironment(simulator)
import XCTest

// Inspect the test icon's context menu. Never tap Delete, Offload, Remove
// from Home Screen, or any confirmation that removes an app or user data.
final class RemovalTests: XCTestCase {
    @MainActor private func capture(_ name: String, board: XCUIApplication) {
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        let tree = XCTAttachment(string: board.debugDescription)
        for (kind, a) in [("screen", shot), ("tree", tree)] {
            a.name = name + "-" + kind
            a.lifetime = .keepAlways
            add(a)
        }
    }

    @MainActor private func observe(_ tag: String) {
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 1.6)
        let icon = board.icons["Zen 专注"].firstMatch
        for _ in 0..<3 {
            if icon.waitForExistence(timeout: 2) && icon.isHittable { break }
            board.swipeLeft()
            Thread.sleep(forTimeInterval: 0.9)
        }
        capture(tag + "-home", board: board)
        guard icon.exists && icon.isHittable && icon.label == "Zen 专注" else {
            XCTFail("Missing hittable Zen test icon")
            return
        }
        icon.press(forDuration: 0.86)
        Thread.sleep(forTimeInterval: 1.7)
        capture(tag + "-menu", board: board)
        let buttons = board.buttons.allElementsBoundByIndex.filter { $0.isHittable }
        let labels = buttons.map(\.label)
        print("ZEN_MENU " + tag + " context " + labels.joined(separator: "|"))
        let removal = buttons.filter { $0.label == "Remove App" || $0.label == "移除 App" }
        if removal.count == 1 {
            // This only opens the standard choice sheet. Cancel is the only
            // action allowed there. No deletion confirmation is ever tapped.
            removal[0].tap()
            Thread.sleep(forTimeInterval: 1.4)
            capture(tag + "-choices", board: board)
            let options = board.buttons.allElementsBoundByIndex.filter { $0.isHittable }
            print("ZEN_MENU " + tag + " choices " + options.map(\.label).joined(separator: "|"))
            let cancel = options.filter { $0.label == "Cancel" || $0.label == "取消" }
            if cancel.count == 1 { cancel[0].tap() }
        }
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 1)
    }

    @MainActor private func launch(_ step: String) {
        let app = XCUIApplication()
        app.launchEnvironment["ZEN_MENU_STEP"] = step
        app.launch()
        let status = app.staticTexts["probeStatus"].firstMatch
        XCTAssertTrue(status.waitForExistence(timeout: 45))
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label BEGINSWITH 'Recorded '"), object: status)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 20), .completed)
        print("ZEN_RECORD " + status.label)
        XCTAssertTrue(status.label.hasPrefix("Recorded " + step + " "))
        app.terminate()
        XCTAssertTrue(app.wait(for: .notRunning, timeout: 10))
    }

    // Look only. Navigate to General and Date & Time if present. Never change
    // Settings, sign into an account, or manipulate a device's clock.
    @MainActor private func inspectSettings(_ stage: String) {
        let prefs = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        prefs.launch()
        defer { prefs.terminate() }
        let general = prefs.staticTexts["General"].firstMatch
        for _ in 0..<3 {
            if general.waitForExistence(timeout: 4) && general.isHittable { break }
            prefs.swipeUp()
        }
        capture(stage + "-settings", board: prefs)
        print("ZEN_SETTINGS " + stage + " root screenTime=\(prefs.staticTexts["Screen Time"].firstMatch.exists) battery=\(prefs.staticTexts["Battery"].firstMatch.exists)")
        guard general.exists && general.isHittable && general.label == "General" else {
            print("ZEN_SETTINGS " + stage + " generalUnavailable")
            return
        }
        general.tap()
        let about = prefs.staticTexts["About"].firstMatch
        guard about.waitForExistence(timeout: 18) else {
            capture(stage + "-unexpected", board: prefs)
            print("ZEN_SETTINGS " + stage + " noAbout")
            return
        }
        let clock = prefs.staticTexts["Date & Time"].firstMatch
        let disk = prefs.staticTexts["iPhone Storage"].firstMatch
        for pass in 0...2 {
            capture(stage + "-general-" + String(pass), board: prefs)
            print("ZEN_SETTINGS " + stage + " general pass=\(pass) dateAndTime=\(clock.exists) storage=\(disk.exists)")
            if clock.exists && clock.isHittable && clock.label == "Date & Time" {
                clock.tap()
                Thread.sleep(forTimeInterval: 2)
                capture(stage + "-clock", board: prefs)
                let toggle = prefs.switches["Set Automatically"].firstMatch
                print("ZEN_SETTINGS " + stage + " automatic found=\(toggle.exists)")
                if toggle.exists {
                    print("ZEN_SETTINGS " + stage + " automatic enabled=\(toggle.isEnabled) state=\(String(describing: toggle.value))")
                }
                return
            }
            if pass != 2 { prefs.swipeUp() }
        }
    }

    @MainActor func testSettingsAvailability() {
        continueAfterFailure = false
        launch("baseline")
        inspectSettings("baseline")
        launch("request")
        inspectSettings("requested")
        launch("clear")
    }

    @MainActor func testBeforeReboot() {
        continueAfterFailure = false
        launch("baseline")
        observe("baseline")
        launch("request")
        observe("terminated")
    }

    @MainActor func testAfterReboot() {
        continueAfterFailure = false
        observe("afterBoot")
        launch("reopen")
        launch("clear")
        observe("cleared")
    }
}
#else
#error("Disposable simulator only")
#endif
