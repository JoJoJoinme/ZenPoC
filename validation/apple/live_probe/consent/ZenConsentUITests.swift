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
    private func consentButton(in scope: XCUIElement, deviceAuthentication: Bool) -> XCUIElement? {
        let label = deviceAuthentication ? "Allow with Passcode" : "Continue"
        let buttons = scope.buttons.allElementsBoundByIndex
        let affirmative = buttons.filter { normalized($0.label) == label && $0.isHittable }
        guard affirmative.count == 1,
              buttons.contains(where: { normalized($0.label) == "Don't Allow" && $0.isHittable }) else { return nil }
        let words = ([scope.label] + scope.staticTexts.allElementsBoundByIndex.map(\.label))
            .map(normalized).joined(separator: " ")
        if deviceAuthentication {
            guard words.contains("Allow Access to Screen Time"),
                  words.contains("Providing \"Zen PoC\" access to Screen Time allows it to see your activity data") else { return nil }
        } else if !words.contains(title) || !words.contains(body) {
            return nil
        }
        return affirmative[0]
    }

    @MainActor
    private func tapPrompt(app: XCUIApplication, system: XCUIApplication, deviceAuthentication: Bool) -> Bool {
        // A newly booted iOS simulator can return control to the app long
        // before the Screen Time service presents its first system sheet.
        let deadline = Date().addingTimeInterval(90)
        // Permission UI can be represented as a sheet, an alert, or a remote
        // view in a window. All four identifying texts must be in one scope.
        repeat {
            for owner in [system, app] where owner.state != .notRunning {
                let scopes = owner.alerts.allElementsBoundByIndex + owner.sheets.allElementsBoundByIndex
                    + owner.windows.allElementsBoundByIndex
                for scope in scopes {
                    if let button = consentButton(in: scope, deviceAuthentication: deviceAuthentication) {
                        evidence(deviceAuthentication ? "before-allow-with-passcode" : "verified-before", app: app, system: system)
                        guard button.exists && button.isHittable else {
                            XCTFail("The verified consent button disappeared before it could be tapped.")
                            return false
                        }
                        button.tap()
                        print(deviceAuthentication ? "ZEN_ALLOW_WITH_PASSCODE_TAP" : "ZEN_CONSENT_SINGLE_CONTINUE_TAP")
                        return true
                    }
                }
            }
            Thread.sleep(forTimeInterval: 1.0)
        } while Date() < deadline
        evidence("unmatched-no-tap", app: app, system: system)
        XCTFail("No uniquely matching Screen Time consent was accessible. No tap made.")
        return false
    }

    @MainActor
    private func exerciseConsent(deviceAuthentication: Bool, minimal: Bool = false) {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = [minimal ? "--authorization-only" : "--consent-start-if-authorized"]
        app.launch()
        let system = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        guard tapPrompt(app: app, system: system, deviceAuthentication: false) else { return }
        Thread.sleep(forTimeInterval: 2)
        evidence("after-single-tap", app: app, system: system)
        if deviceAuthentication {
            guard tapPrompt(app: app, system: system, deviceAuthentication: true) else { return }
            Thread.sleep(forTimeInterval: 2)
            evidence("after-allow-with-passcode", app: app, system: system)
        }
        Thread.sleep(forTimeInterval: 6)
        evidence("last-observation", app: app, system: system)
    }

    @MainActor
    func testMinimalRequest() { exerciseConsent(deviceAuthentication: true, minimal: true) }

    @MainActor
    func testVisibleConsent() { exerciseConsent(deviceAuthentication: false) }

    @MainActor
    func testRequestDeviceAuthentication() { exerciseConsent(deviceAuthentication: true) }
}
#else
#error("Consent UI probe is simulator-only")
#endif
