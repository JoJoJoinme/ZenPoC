#if targetEnvironment(simulator)
import SwiftUI
@main
struct ZenCanaryApp: App {
    var body: some Scene {
        WindowGroup {
            ZStack {
                Color.green.ignoresSafeArea()
                Text("ZEN TEST APP IS OPEN").font(.headline).foregroundStyle(.black)
            }
        }
    }
}
#else
#error("CI simulator only")
#endif
