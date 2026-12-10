// Compiled only for the simulator. No app installation or Screen Time request.
#if targetEnvironment(simulator)
import Foundation
import LocalAuthentication

let context = LAContext()
var error: NSError?
let available = context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error)
var result: [String: Any] = ["available": available, "scope": "simulator-process"]
if let error {
    result["error"] = ["domain": error.domain, "code": error.code,
                       "description": error.localizedDescription] as [String: Any]
}
let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
#else
#error("This diagnostic belongs to the disposable simulator.")
#endif
