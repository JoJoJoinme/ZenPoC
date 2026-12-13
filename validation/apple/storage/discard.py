"""Try deleting the current test run's temporary empty app, then inspect a fresh install.
No Apple distribution signatures, user accounts, phone, session, app tokens or real Zen bundle involved.
"""
import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import time
from uuid import uuid4

from verify import ctl, destination, MODEL, check_bundle, sdk_details
from interface.verify import copy_project

HERE = Path(__file__).resolve().parent


def build_sample(root, trial, sdk):
    """Build a separate, disposable SwiftUI app with no App Group or Screen Time links."""
    app = root / "Sample.app"
    app.mkdir()
    source = root / "Sample.swift"
    source.write_text((HERE / "SampleApp.swift").read_text().replace("__TRIAL__", trial))
    binary = app / "Sample"
    subprocess.run(["xcrun", "--sdk", "iphonesimulator", "swiftc", "-target", "arm64-apple-ios16.0-simulator",
                    "-swift-version", "5", "-sdk", sdk, "-parse-as-library", "-module-name", "Sample",
                    str(source), "-o", str(binary)], check=True, timeout=130)
    linked = subprocess.check_output(["xcrun", "otool", "-L", str(binary)], text=True, timeout=20)
    assert not any(k in linked for k in ("FamilyControls.framework", "ManagedSettings.framework", "DeviceActivity.framework"))
    info = {"CFBundleName": "Sample", "CFBundleDisplayName": "Try" + trial[:7],
            "CFBundleExecutable": "Sample", "CFBundleIdentifier": "dev.zenpoc.sample.x" + trial,
            "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
            "MinimumOSVersion": "16.0", "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
            "LSRequiresIPhoneOS": True, "UIDeviceFamily": [1], "UILaunchScreen": {},
            "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False}}
    (app / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True, timeout=40)
    return app


def perform(out, root, recover=False, category=False):
    trial = uuid4().hex[:10]
    label = "Zen" + trial[:7]
    bundle = "dev.zenpoc.discard.x" + trial
    group = "group." + bundle
    out.mkdir(parents=True, exist_ok=True)
    result = {"trial": trial, "label": label, "bundle": bundle, "authorizationRequested": False,
              "scope": "Unapproved empty disposable simulator fixture, not an actual Zen session",
              "appleDevice": False, "sdk": sdk_details("iphonesimulator", 27), "events": []}

    result["cleanup"] = "model" if recover or category else "direct"
    if category:
        result["category"] = "Requested all with no exception tokens"
        result["sample"] = "dev.zenpoc.sample.x" + trial

    def note(stage, **row):
        item = {"stage": stage, "time": time.time(), **row}
        print(item, flush=True)
        result["events"].append(item)
        (out / "discard.json").write_text(json.dumps(result, indent=2) + "\n")

    project, scheme, _ = copy_project(root, "release")
    assert root.resolve() in project.resolve().parents
    info = project.parent / "Config/ZenApp-Info.plist"
    fields = plistlib.loads(info.read_bytes())
    fields["CFBundleDisplayName"] = label
    fields["ZenMeasurementMode"] = "category" if category else result["cleanup"]
    info.write_bytes(plistlib.dumps(fields))
    source = (HERE / "RemovalProbe.swift").read_text()
    if source.count("__TRIAL__") != 1:
        raise ValueError("Unexpected simulator control source")
    (project.parent / "App/ZenApp.swift").write_text(source.replace("__TRIAL__", trial))
    template = (HERE / "DiscardTests.swift").read_text()
    template = template.replace("__SAMPLE__", "enabled" if category else "disabled")
    (project.parent / "ZenConsentUITests.swift").write_text(template.replace("__TRIAL__", trial))
    derived = root / "DerivedData"
    note("buildingUniqueApp")
    subprocess.run(["xcodebuild", "-project", str(project), "-scheme", scheme, "-configuration", "Release",
                    "-sdk", "iphonesimulator", "-destination", "generic/platform=iOS Simulator", "-derivedDataPath",
                    str(derived), "ARCHS=arm64", "ONLY_ACTIVE_ARCH=YES", "ZEN_BUNDLE_ID=" + bundle,
                    "ZEN_APP_GROUP=" + group, "build-for-testing"], check=True, timeout=270)
    products = derived / "Build/Products"
    app = products / "Release-iphonesimulator/ZenApp.app"
    assert check_bundle(app, False, expected_id=bundle, expected_group=group) == bundle
    assert plistlib.loads((app / "Info.plist").read_bytes())["CFBundleDisplayName"] == label
    plan, = list(products.glob("*.xctestrun"))
    if category:
        sample = build_sample(root, trial, result["sdk"]["sdkPath"])
    _, runtime = destination()
    device = ctl("create", "ZenMenu-" + trial, MODEL, runtime)
    assert len(device) == 36

    def installed():
        inventory = ctl("listapps", device, timeout=215)
        parsed = plistlib.loads(subprocess.check_output(
            ["plutil", "-convert", "xml1", "-o", "-", "--", "-"], input=inventory.encode(), timeout=20))
        assert isinstance(parsed, dict) and parsed
        return bundle in parsed

    def install():
        ctl("install", device, str(app), timeout=315)
        assert installed()
        return Path(ctl("get_app_container", device, bundle, "data", timeout=190))

    try:
        note("created", model=MODEL, runtime=runtime)
        ctl("bootstatus", device, "-b", timeout=260)
        if category:
            ctl("install", device, str(sample), timeout=310)
            note("installedSample")
        # XCTest installs the uniquely named test host as part of its run.
        # Probe the inventory only after SpringBoard has fully initialized.
        note("startingTest")
        xcresult = root / "delete.xcresult"
        test = subprocess.run(["xcodebuild", "-xctestrun", str(plan), "-destination", "id=" + device,
                               "-destination-timeout", "85", "-resultBundlePath", str(xcresult),
                               "-parallel-testing-enabled", "NO", "-only-testing:ZenConsentUITests/DiscardTests",
                               "test-without-building"], timeout=660)
        note("testCompleted", exit=test.returncode)
        if xcresult.is_dir():
            details = json.loads(subprocess.check_output(
                ["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", str(xcresult)],
                text=True, timeout=100))
            (out / "test-summary.json").write_text(json.dumps(details, indent=2) + "\n")
            attachments = out / "discard-attachments"
            try:
                subprocess.run(["xcrun", "xcresulttool", "export", "attachments", "--path", str(xcresult),
                                "--output-path", str(attachments)], timeout=85, check=True)
            finally:
                for f in attachments.rglob("*"):
                    if f.is_file() and f.suffix.lower() in (".mp4", ".mov", ".m4v"):
                        f.unlink()
        test.check_returncode()
        assert details["passedTests"] == details["totalTestCount"] == 1 and not details["skippedTests"]
        still_installed = installed()
        note("afterTest", exit=test.returncode, installed=still_installed)
        if still_installed:
            raise ValueError("Confirmed absence required before reinstall")
        fresh = install()
        note("reinstalled")
        env = dict(os.environ, SIMCTL_CHILD_ZEN_MENU_STEP="clear")
        launch = ctl("launch", device, bundle, timeout=180, env=env)
        pid = int(launch.split(":")[-1].strip())
        target = fresh / ("Documents/menu-" + trial + "-clear.json")
        for _ in range(240):
            if target.exists():
                break
            time.sleep(0.25)
        record = json.loads(target.read_text())
        assert record["trial"] == trial and record["pid"] == pid and record["action"] == "clear"
        note("newLaunch", record=record)
        assert record["after"] == "--" and record["authorization"] == "Not Determined"
        if category:
            assert record["categoryAfter"] == "unset"
        if recover or category:
            assert record["model"]["empty"] and record["model"]["ready"]
            assert record["model"]["after"] == "IDLE"
            if record["before"] != "--":
                assert record["model"]["before"] == "RECOVERING"
                assert not record["model"]["activeAfter"]
    finally:
        ctl("delete", device, timeout=120)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--recover", action="store_true", help="Use the original SessionModel foreground path")
    parser.add_argument("--category", action="store_true", help="Compare a separate temporary app before/after a category request")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zen-discard-") as folder:
        perform(args.out, Path(folder), args.recover, args.category)
