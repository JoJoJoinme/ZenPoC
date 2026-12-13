// Simulator-only deletion of this run's own freshly generated test fixture.
// The normal Zen bundle, unrelated apps, and physical devices aren't valid targets.
#if targetEnvironment(simulator)
import XCTest

final class DiscardTests: XCTestCase {
    private let trial = "__TRIAL__"

    @MainActor private func capture(_ name: String, _ board: XCUIApplication) {
        let screen = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        let tree = XCTAttachment(string: board.debugDescription)
        for (suffix, attachment) in [("screen", screen), ("tree", tree)] {
            attachment.lifetime = .keepAlways
            attachment.name = name + "-" + suffix
            add(attachment)
        }
    }

    // Use the home screen and a real state-changing button, not simctl launch.
    // Never tap an unknown app, shield, authentication prompt or system dialog.
    @MainActor private func trySample(_ stage: String) {
        let label = "Try" + String(trial.prefix(7))
        let target = XCUIApplication(bundleIdentifier: "dev.zenpoc.sample.x" + trial)
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 1.25)
        let icon = board.icons[label].firstMatch
        for _ in 0..<4 {
            if icon.waitForExistence(timeout: 2) && icon.isHittable { break }
            board.swipeLeft()
            Thread.sleep(forTimeInterval: 1)
        }
        guard icon.exists && icon.isHittable && icon.label == label else {
            capture(stage + "-missing", board)
            XCTFail("Missing this run's second test icon")
            return
        }
        icon.tap()
        Thread.sleep(forTimeInterval: 2)
        var usable = false
        if target.wait(for: .runningForeground, timeout: 12) {
            let title = target.staticTexts["Sample " + trial].firstMatch
            let button = target.buttons["changeSample"].firstMatch
            if title.waitForExistence(timeout: 8), button.exists, button.isHittable,
               button.label == "Check access" {
                button.tap()
                let response = XCTNSPredicateExpectation(
                    predicate: NSPredicate(format: "label == 'Confirmed'"), object: button)
                usable = XCTWaiter.wait(for: [response], timeout: 8) == .completed
            }
        }
        print("ZEN_SAMPLE " + stage + " changed=" + String(usable))
        capture(stage, usable ? target : board)
        if stage == "before" { XCTAssertTrue(usable, "A usable baseline is required") }
        if target.state != .notRunning { target.terminate() }
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 1.5)
    }

    @MainActor func testDiscardUniqueFixture() {
        continueAfterFailure = false
        guard trial.count == 10, trial.allSatisfy({ $0.isHexDigit }),
              ProcessInfo.processInfo.environment["SIMULATOR_DEVICE_NAME"] == "ZenMenu-" + trial else {
            XCTFail("Expected the new simulator created for this trial")
            return
        }
        let checkCategory = "__SAMPLE__" == "enabled"
        if checkCategory { trySample("before") }
        let label = "Zen" + String(trial.prefix(7))
        let app = XCUIApplication(bundleIdentifier: "dev.zenpoc.discard.x" + trial)
        app.launchEnvironment["ZEN_MENU_STEP"] = "request"
        app.launch()
        let status = app.staticTexts["probeStatus"].firstMatch
        XCTAssertTrue(status.waitForExistence(timeout: 35))
        let done = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label BEGINSWITH 'Recorded '"), object: status)
        XCTAssertEqual(XCTWaiter.wait(for: [done], timeout: 40), .completed)
        print("ZEN_DISCARD observed " + status.label)
        let expected = "Recorded request -- 11 new"
        let matched = checkCategory ? status.label.hasPrefix(expected + " category=") : status.label == expected
        guard matched else {
            XCTFail("This control needs both requested values and a new fixture")
            return
        }
        app.terminate()
        XCTAssertTrue(app.wait(for: .notRunning, timeout: 15))
        if checkCategory { trySample("whileRequested") }
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 1.5)
        let icon = board.icons[label].firstMatch
        for _ in 0..<3 {
            if icon.waitForExistence(timeout: 2) && icon.isHittable { break }
            board.swipeLeft()
            Thread.sleep(forTimeInterval: 1)
        }
        guard icon.exists && icon.isHittable && icon.label == label else {
            capture("missingIcon", board)
            XCTFail("The disposable icon is absent")
            return
        }
        icon.press(forDuration: 0.86)
        Thread.sleep(forTimeInterval: 1.6)
        let remove = board.buttons["Remove App"].firstMatch
        guard remove.exists && remove.isHittable && remove.label == "Remove App" else {
            capture("noRemoveChoice", board)
            XCTFail("No unambiguous Remove App choice")
            return
        }
        remove.tap()
        Thread.sleep(forTimeInterval: 1.5)
        func addressed(_ verb: String, _ button: String) -> XCUIElement? {
            let expected = verb + " \"" + label + "\"?"
            func normalized(_ s: String) -> String {
                s.replacingOccurrences(of: "“", with: "\"").replacingOccurrences(of: "”", with: "\"")
            }
            for scope in board.alerts.allElementsBoundByIndex + board.sheets.allElementsBoundByIndex
                + board.windows.allElementsBoundByIndex {
                let titles = [scope.label] + scope.staticTexts.allElementsBoundByIndex.map(\.label)
                let choices = scope.buttons.allElementsBoundByIndex.filter { $0.isHittable }
                let matches = choices.filter { $0.label == button }
                guard titles.map(normalized).contains(expected), matches.count == 1,
                      choices.contains(where: { $0.label == "Cancel" }) else { continue }
                return matches[0]
            }
            return nil
        }
        capture("selection", board)
        guard let choice = addressed("Remove", "Delete App") else {
            XCTFail("No verified test app deletion option")
            return
        }
        choice.tap()
        Thread.sleep(forTimeInterval: 1.4)
        capture("confirmation", board)
        guard let confirm = addressed("Delete", "Delete") else {
            XCTFail("No exact confirmation for disposable app")
            return
        }
        confirm.tap()
        print("ZEN_DISCARD confirmed " + label)
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: icon)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 40), .completed)
        capture("after", board)
        print("ZEN_DISCARD disappeared " + label)
        if checkCategory { trySample("afterDeletion") }
    }
}
#else
#error("Never build for a physical device")
#endif
