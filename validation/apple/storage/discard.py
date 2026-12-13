"""Try deleting the current test run's temporary empty app, then inspect a fresh install.
No signatures, user accounts, phone, session, app tokens or real Zen bundle involved.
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


def perform(out, root):
    trial = uuid4().hex[:10]
    label = "Zen" + trial[:7]
    bundle = "dev.zenpoc.discard.x" + trial
    group = "group." + bundle
    out.mkdir(parents=True, exist_ok=True)
    result = {"trial": trial, "label": label, "bundle": bundle, "authorizationRequested": False,
              "scope": "Unapproved empty disposable simulator fixture, not an actual Zen session",
              "appleDevice": False, "sdk": sdk_details("iphonesimulator", 27), "events": []}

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
    info.write_bytes(plistlib.dumps(fields))
    source = (HERE / "RemovalProbe.swift").read_text()
    anchor = "        let before = sample()"
    if source.count("__TRIAL__") != 1 or source.count(anchor) != 1:
        raise ValueError("Unexpected probe template")
    source = source.replace("__TRIAL__", trial).replace(anchor, '''
        guard Bundle.main.bundleIdentifier == "dev.zenpoc.discard.x" + trial,
              let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: "group.dev.zenpoc.discard.x" + trial)
              else { throw ZenError("Temporary test group unavailable") }
        let mark = folder.appendingPathComponent("zen-temporary-test.txt")
        let found = FileManager.default.fileExists(atPath: mark.path)
        if action == "request" {
            guard !found else { throw ZenError("Not a fresh install") }
            try trial.write(to: mark, atomically: true, encoding: .utf8)
            guard (try String(contentsOf: mark, encoding: .utf8)) == trial else { throw ZenError("Marker missing") }
        }
''' + anchor)
    source = source.replace('"marker": marker,', '"marker": marker, "groupMarkerAtLaunch": found,')
    (project.parent / "App/ZenApp.swift").write_text(source)
    template = (HERE / "DiscardTests.swift").read_text()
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
    _, runtime = destination()
    device = ctl("create", "ZenMenu-" + trial, MODEL, runtime)
    assert len(device) == 36

    def installed():
        inventory = ctl("listapps", device, timeout=140)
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
        assert not installed()
        old = install()
        note("installed")
        xcresult = root / "delete.xcresult"
        test = subprocess.run(["xcodebuild", "-xctestrun", str(plan), "-destination", "id=" + device,
                               "-destination-timeout", "85", "-resultBundlePath", str(xcresult),
                               "-parallel-testing-enabled", "NO", "-only-testing:ZenConsentUITests/DiscardTests",
                               "test-without-building"], timeout=515)
        still_installed = installed()
        note("afterTest", exit=test.returncode, installed=still_installed)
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
        if still_installed:
            raise ValueError("Confirmed absence required before reinstall")
        fresh = install()
        note("reinstalled", changedContainer=old != fresh)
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
        assert record["after"] == "--" and record["authorization"] == "Not Determined"
        note("newLaunch", record=record)
    finally:
        ctl("delete", device, timeout=120)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    with tempfile.TemporaryDirectory(prefix="zen-discard-") as folder:
        perform(parser.parse_args().out, Path(folder))
