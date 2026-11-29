#if targetEnvironment(simulator)
import XCTest

final class ScreenTimeConsentTests: XCTestCase {
    // Text transcribed from the iOS 27.2 simulator's observed system dialog.
    private let title = "\"Zen PoC\" Would Like to Access Screen Time"
    private let body = "Providing \"Zen PoC\" access to Screen Time may allow it to see your activity data, restrict content, and limit the usage of apps and websites."

    private func normalized(_ raw: String) -> String {
        raw.replacingOccurrences(of: "“", with: "\"")
            .replacingOccurrences(of: "”", with: "\"")
            .replacingOccurrences(of: "’", with: "'")
            .split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    @MainActor
    private func evidence(_ stage: String, app: XCUIApplication, system: XCUIApplication) {
        let image = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        image.name = stage + "-screen"
        image.lifetime = .keepAlways
        add(image)
        let tree = XCTAttachment(string: [("Zen", app), ("SpringBoard", system)].map {
            $0.0 + "\n" + ($0.1.state == .notRunning ? "not running" : $0.1.debugDescription)
        }.joined(separator: "\n"))
        tree.name = stage + "-accessibility"
        tree.lifetime = .keepAlways
        add(tree)
    }

    @MainActor
    private func consentButton(in scope: XCUIElement) -> XCUIElement? {
        let buttons = scope.buttons.allElementsBoundByIndex
        let affirmative = buttons.filter { normalized($0.label) == "Continue" && $0.isHittable }
        guard affirmative.count == 1,
              buttons.contains(where: { normalized($0.label) == "Don't Allow" && $0.isHittable }) else { return nil }
        let words = ([scope.label] + scope.staticTexts.allElementsBoundByIndex.map(\.label))
            .map(normalized).joined(separator: " ")
        guard words.contains(title), words.contains(body) else { return nil }
        return affirmative[0]
    }

    @MainActor
    func testVisibleConsent() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--consent-start-if-authorized"]
        app.launch()
        let system = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let deadline = Date().addingTimeInterval(18)
        // Permission UI can be represented as a sheet, an alert, or a remote
        // view in a window. All four identifying texts must be in one scope.
        repeat {
            for owner in [system, app] where owner.state != .notRunning {
                let scopes = owner.alerts.allElementsBoundByIndex + owner.sheets.allElementsBoundByIndex
                    + owner.windows.allElementsBoundByIndex
                for scope in scopes {
                    if let button = consentButton(in: scope) {
                        evidence("verified-before", app: app, system: system)
                        guard button.exists && button.isHittable else {
                            XCTFail("The verified consent button disappeared before it could be tapped.")
                            return
                        }
                        button.tap()
                        print("ZEN_CONSENT_SINGLE_CONTINUE_TAP")
                        Thread.sleep(forTimeInterval: 2)
                        evidence("after-single-tap", app: app, system: system)
                        // No action on a subsequent identity, biometric or password screen.
                        Thread.sleep(forTimeInterval: 6)
                        evidence("last-observation", app: app, system: system)
                        return
                    }
                }
            }
            Thread.sleep(forTimeInterval: 0.4)
        } while Date() < deadline
        evidence("unmatched-no-tap", app: app, system: system)
        XCTFail("No uniquely matching Screen Time consent was accessible. No tap made.")
    }
}
#else
#error("Consent UI probe is simulator-only")
#endif
