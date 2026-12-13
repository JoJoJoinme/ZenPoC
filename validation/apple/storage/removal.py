"""Compare SpringBoard choices on fresh, non-authorized simulators without deleting an app."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4

from verify import ctl, destination, MODEL, check_bundle, sdk_details
from interface.verify import copy_project

HERE = Path(__file__).resolve().parent


def perform(out, root, preferences=False):
    trial = uuid4().hex[:10]
    out.mkdir(parents=True, exist_ok=True)
    report = {"trial": trial, "hardware": False, "authorizationRequested": False,
              "scope": "SpringBoard menu observation only. No session or delete confirmation.",
              "sdk": sdk_details("iphonesimulator", 27), "events": []}

    if preferences:
        report["scope"] = "General settings visibility only on an unapproved empty simulator"

    def note(stage, **data):
        row = {"stage": stage, "time": time.time(), **data}
        report["events"].append(row)
        (out / "removal.json").write_text(json.dumps(report, indent=2) + "\n")
        print(row, flush=True)

    project, scheme, _ = copy_project(root, "release")
    src = (HERE / "RemovalProbe.swift").read_text()
    assert src.count("__TRIAL__") == 1 and root.resolve() in project.resolve().parents
    (project.parent / "App/ZenApp.swift").write_text(src.replace("__TRIAL__", trial))
    shutil.copyfile(HERE / "RemovalTests.swift", project.parent / "ZenConsentUITests.swift")
    derived = root / "DerivedData"
    note("building")
    subprocess.run(["xcodebuild", "-project", str(project), "-scheme", scheme, "-configuration", "Release",
                    "-sdk", "iphonesimulator", "-destination", "generic/platform=iOS Simulator", "-derivedDataPath",
                    str(derived), "ARCHS=arm64", "ONLY_ACTIVE_ARCH=YES", "build-for-testing"], check=True, timeout=275)
    products = derived / "Build/Products"
    bundle = check_bundle(products / "Release-iphonesimulator/ZenApp.app", False, channel="release")
    plan, = list(products.glob("*.xctestrun"))
    _, runtime = destination()
    device = ctl("create", "ZenMenu-" + trial, MODEL, runtime)

    def exercise(method, actions):
        xcresult = root / (method + ".xcresult")
        note(method)
        test = subprocess.run(["xcodebuild", "-xctestrun", str(plan), "-destination", "id=" + device,
                               "-destination-timeout", "100", "-resultBundlePath", str(xcresult),
                               "-parallel-testing-enabled", "NO", "-only-testing:ZenConsentUITests/RemovalTests/" + method,
                               "test-without-building"], timeout=465)
        if xcresult.is_dir():
            summary = json.loads(subprocess.check_output(
                ["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", str(xcresult)],
                text=True, timeout=85))
            (out / (method + ".json")).write_text(json.dumps(summary, indent=2) + "\n")
            attachments = out / (method + "-attachments")
            try:
                subprocess.run(["xcrun", "xcresulttool", "export", "attachments", "--path", str(xcresult),
                                "--output-path", str(attachments)], timeout=85, check=True)
            finally:
                for f in attachments.rglob("*"):
                    if f.is_file() and f.suffix.lower() in (".mp4", ".mov", ".m4v"):
                        f.unlink()
        test.check_returncode()
        assert summary["passedTests"] == summary["totalTestCount"] == 1 and summary["skippedTests"] == 0
        folder = Path(ctl("get_app_container", device, bundle, "data", timeout=160)) / "Documents"
        for step in actions:
            obs = json.loads((folder / ("menu-" + trial + "-" + step + ".json")).read_text())
            (out / (step + ".json")).write_text(json.dumps(obs, indent=2) + "\n")
            assert obs["trial"] == trial and obs["action"] == step and obs["authorization"] == "Not Determined"
            assert obs["marker"] == (step in ("reopen", "clear"))
            if step == "baseline":
                assert obs["before"] == obs["after"] == "--"
            if step == "clear":
                assert obs["after"] == "--"
            note(step, before=obs["before"], after=obs["after"], marker=obs["marker"])

    try:
        note("boot", model=MODEL, runtime=runtime)
        ctl("bootstatus", device, "-b", timeout=240)
        if preferences:
            exercise("testSettingsAvailability", ["baseline", "request", "clear"])
            note("settingsExamined")
            return
        exercise("testBeforeReboot", ["baseline", "request"])
        ctl("shutdown", device, timeout=135)
        note("stopped")
        ctl("bootstatus", device, "-b", timeout=245)
        note("bootedAgain")
        exercise("testAfterReboot", ["reopen", "clear"])
        note("observed")
    finally:
        # Always dispose of this script's own simulator. CI uses an ephemeral host.
        if len(device) == 36:
            ctl("delete", device, timeout=100)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--preferences", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zen-menu-") as folder:
        perform(args.out, Path(folder), args.preferences)
