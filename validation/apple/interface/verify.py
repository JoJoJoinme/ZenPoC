"""Run channel-specific UI tests on an empty iPhone simulator. No user credentials."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from check import CHANNELS, ROOT, check_bundle, sdk_details
from ci_simulator import destination
from live_probe.consent import driver
from uuid import uuid4


def copy_project(workspace, channel):
    project = workspace / "Project"
    for name in ("App", "Config", "Shared", "Monitor", "Shield", "ShieldAction", "ZenPoC.xcodeproj"):
        shutil.copytree(ROOT / name, project / name)
    scheme = driver.prepare(project, interface=channel)
    app = project / "App/ZenApp.swift"
    if app.read_bytes() != (ROOT / "App/ZenApp.swift").read_bytes():
        raise ValueError("Unexpected app entry point")
    return project / "ZenPoC.xcodeproj", scheme, hashlib.sha256(app.read_bytes()).hexdigest()


def capture_failure_in_copy(project):
    """Observe a thrown public authorization error. Do not change the success or failure behavior."""
    source = project.parent / "App/SessionModel.swift"
    original = ROOT / "App/SessionModel.swift"
    if source.resolve() == original.resolve() or source.read_bytes() != original.read_bytes():
        raise ValueError("Expected a fresh copy for diagnostic logging")
    text = source.read_text()
    where = '            authorizationError = "未能确认权限。'
    if text.count(where) != 1:
        raise ValueError("Authorization error site changed")
    probe = """            #if targetEnvironment(simulator)
            let failure = error as NSError
            let row: [String: Any] = [
                "domain": failure.domain, "code": failure.code, "type": String(reflecting: type(of: error)),
                "case": String(describing: error), "description": error.localizedDescription,
                "os": ProcessInfo.processInfo.operatingSystemVersionString,
                "authorizationStatus": String(describing: AuthorizationCenter.shared.authorizationStatus)
            ]
            if let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
                let path = folder.appendingPathComponent("zen-authorization-error.json")
                try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]).write(to: path, options: .atomic)
            }
            #endif
"""
    source.write_text(text.replace(where, probe + where))
    return hashlib.sha256(source.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--channel", required=True, choices=CHANNELS)
    prompt = parser.add_mutually_exclusive_group()
    prompt.add_argument("--pending", action="store_true", help="Test recovery when the simulator never surfaces a dialog")
    prompt.add_argument("--denial", action="store_true", help="Attempt to deny the app's real Screen Time request on a clean simulator")
    prompt.add_argument("--approval", action="store_true", help="Observe a fresh simulator up to device authentication")
    prompt.add_argument("--lab", action="store_true", help="Separately identified lab app with three replacement services")
    prompt.add_argument("--diagnostic", action="store_true", help="Also capture the error returned in a temporary simulator copy")
    args = parser.parse_args()
    test_class = "ZenInterfaceTests"
    if args.denial:
        test_class = "ZenPermissionTests/testScreenTimeDenial"
    if args.pending:
        test_class = "ZenPermissionTests/testUnansweredRequest"
    if args.approval or args.diagnostic:
        test_class = "ZenPermissionTests/testRequestAndCheckApproval"
    if args.lab:
        test_class = "FlowTests/testSessionFlow"
    requesting = args.denial or args.pending or args.approval or args.diagnostic
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = {"channel": args.channel, "requestScreenTime": requesting, "test": test_class,
              "expectedTests": 1 if requesting or args.lab else 3,
              "sdk": sdk_details("iphonesimulator", 27)}
    _, config = CHANNELS[args.channel]

    def status(stage, **facts):
        result.update(stage=stage, **facts)
        print(stage, flush=True)
        (out / "interface.json").write_text(json.dumps(result, indent=2) + "\n")

    with tempfile.TemporaryDirectory(prefix="zen-interface-") as scratch:
        root = Path(scratch)
        project, scheme, digest = copy_project(root, args.channel)
        if args.diagnostic:
            status("recordingThrownErrors", scope="Simulator copy logging errors only. No device credentials.",
                   diagnosticModelSHA256=capture_failure_in_copy(project))
        if args.lab:
            from process.verify import compile_lab
            folder = root / "Lab"
            folder.mkdir()
            group = "group.dev.zenpoc.lab.x" + uuid4().hex[:12]
            status("buildingLab", scope="Simulated permission, picker, monitoring and settings. No device restrictions.",
                   actualScreenTime=False, entrySHA256=digest)
            lab_bundle, lab_app = compile_lab(folder, result["sdk"]["sdkPath"], group, channel=args.channel)["UI"]
            runner = (HERE.parent / "process" / "FlowTests.swift").read_text()
            if runner.count("__LAB_BUNDLE__") != 1:
                raise ValueError("Missing lab bundle placeholder")
            (project.parent / "ZenConsentUITests.swift").write_text(runner.replace("__LAB_BUNDLE__", lab_bundle))
        derived = root / "DerivedData"
        status("building", entrySHA256=digest)
        subprocess.run(["xcodebuild", "-project", str(project), "-scheme", scheme,
                        "-configuration", config, "-sdk", "iphonesimulator",
                        "-destination", "generic/platform=iOS Simulator",
                        "-derivedDataPath", str(derived), "ARCHS=arm64", "ONLY_ACTIVE_ARCH=YES",
                        "build-for-testing"], check=True, timeout=280)
        products = derived / "Build/Products"
        app = products / (config + "-iphonesimulator") / "ZenApp.app"
        bundle = check_bundle(app, False, channel=args.channel)
        device, runtime = destination()
        plans = list(products.glob("*.xctestrun"))
        if len(plans) != 1:
            raise ValueError("Expected one compiled test plan")
        if args.lab:
            from storage.verify import ctl
            from ci_simulator import MODEL
            device = ctl("create", "ZenFlowLab-" + group[-6:], MODEL, runtime)
            status("booting", runtime=runtime, bundle=lab_bundle, runnerHost=bundle)
        else:
            status("booting", runtime=runtime, bundle=bundle)
        subprocess.run(["xcrun", "simctl", "bootstatus", device, "-b"], check=True, timeout=280)
        if args.lab:
            ctl("install", device, str(lab_app), timeout=300)
        receipt = None
        if args.diagnostic:
            from storage.verify import ctl
            # Resolve the container while the simulator is known to be booted.
            ctl("install", device, str(app), timeout=205)
            container = Path(ctl("get_app_container", device, bundle, "data", timeout=185))
            receipt = container / "Documents/zen-authorization-error.json"
            if receipt.exists():
                raise RuntimeError("Use a clean simulator without a previous error observation")
        xcresult = root / "UI.xcresult"
        status("testing")
        command = ["xcodebuild", "-xctestrun", str(plans[0]), "-destination", f"id={device}",
                   "-destination-timeout", "100", "-resultBundlePath", str(xcresult),
                   "-parallel-testing-enabled", "NO", f"-only-testing:ZenConsentUITests/{test_class}",
                   "test-without-building"]
        try:
            testing = subprocess.run(command, timeout=740)
        except subprocess.TimeoutExpired:
            status("timedOut")
            raise
        finally:
            if receipt and receipt.is_file():
                record = json.loads(receipt.read_text())
                (out / "authorization-error.json").write_text(json.dumps(record, indent=2) + "\n")
                print("Observation of the thrown authorization error", record, flush=True)
        status("collecting", exitCode=testing.returncode)
        if xcresult.is_dir():
            # The XCTest counts decide the result. Don't lose them to a slow
            # optional attachment export, especially on a cold simulator.
            data = json.loads(subprocess.check_output(
                ["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", str(xcresult)],
                text=True, timeout=105))
            (out / "interface-summary.json").write_text(json.dumps(data, indent=2) + "\n")
            status("checked", passed=data.get("passedTests"), failed=data.get("failedTests"),
                   total=data.get("totalTestCount"), skipped=data.get("skippedTests"))
            if requesting or testing.returncode:
                attachments = out / "interface-attachments"
                try:
                    export = subprocess.run(
                        ["xcrun", "xcresulttool", "export", "attachments", "--path", str(xcresult),
                         "--output-path", str(attachments)], timeout=100)
                    result["attachmentExport"] = export.returncode
                except subprocess.TimeoutExpired:
                    result["attachmentExport"] = "timedOut"
                finally:
                    for item in attachments.rglob("*"):
                        if item.is_file() and item.suffix.lower() in (".mp4", ".mov", ".m4v"):
                            item.unlink()
                    status("checked")
        testing.check_returncode()
        if not (result.get("passed") == result["expectedTests"] == result.get("total") and
                result.get("failed") == 0 and result.get("skipped") == 0):
            raise RuntimeError("Incomplete UI test result")
        status("passed")


if __name__ == "__main__":
    main()
