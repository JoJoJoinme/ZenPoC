// Ordinary disposable app for a home-screen interaction test. No entitlements.
#if targetEnvironment(simulator)
import SwiftUI

@main
struct SampleApp: App {
    @State private var used = false
    var body: some Scene {
        WindowGroup {
            VStack(spacing: 24) {
                Text("Sample " + "__TRIAL__").font(.title)
                Button(used ? "Confirmed" : "Check access") { used = true }
                    .buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("changeSample")
            }
        }
    }
}
#else
#error("Simulator fixture only")
#endif
