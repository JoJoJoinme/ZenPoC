"""On an ephemeral iOS 27 simulator, run a real (unassisted) individual request."""
import argparse
import json
import os
import re
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Installed under validation/apple/live_probe when integrated.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from ci_simulator import destination
from check import ROOT, check_bundle, sdk_details

CANARY_ID = "dev.zenpoc.ci.canary"


def run(*args, timeout=30):
    return subprocess.check_output(args, timeout=timeout, text=True).strip()


def ctl(*args, timeout=30):
    return run("xcrun", "simctl", *args, timeout=timeout)


def make_canary(tmp):
    app = tmp / "ZenCanary.app"
    app.mkdir()
    sdk = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path")
    subprocess.run(["xcrun", "--sdk", "iphonesimulator", "swiftc", "-swift-version", "5", "-sdk", sdk,
                    "-parse-as-library", "-target", "arm64-apple-ios16.0-simulator",
                    str(HERE / "Canary.swift"), "-o", str(app / "ZenCanary")], check=True, timeout=60)
    data = {"CFBundleName": "Zen Canary", "CFBundleDisplayName": "Zen Canary", "CFBundleExecutable": "ZenCanary",
            "CFBundleIdentifier": CANARY_ID, "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
            "CFBundleShortVersionString": "1.0", "MinimumOSVersion": "16.0",
            "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "UIDeviceFamily": [1], "LSRequiresIPhoneOS": True,
            "UILaunchScreen": {}, "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False}}
    (app / "Info.plist").write_bytes(plistlib.dumps(data))
    run("codesign", "--force", "--sign", "-", str(app))
    return app


def await_record(file, stages, seconds):
    until = time.monotonic() + seconds
    latest = None
    while time.monotonic() < until:
        if file.exists():
            latest = json.loads(file.read_text())
            if latest["stage"] in stages:
                break
        time.sleep(0.5)
    return latest


def perform(out, reboot):
    started = time.monotonic()
    report = {"phase": "start", "events": [], "registrationMode": "actual individual authorization"}
    report_file = out / "live-probe.json"

    def note(stage, **data):
        event = {"stage": stage, "timeUTCSeconds": time.time(), **data}
        report["phase"] = stage
        report["events"].append(event)
        report_file.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        print(stage, "elapsed_seconds", round(time.monotonic() - started, 1), flush=True)

    note("starting", sdk=sdk_details("iphonesimulator", 27))
    device, runtime = destination()
    note("selected", device=device, runtime=runtime)
    with tempfile.TemporaryDirectory(prefix="zen-real-auth-") as temp:
        tmp = Path(temp)
        project = tmp / "Project"
        for name in ["App", "Config", "Shared", "Monitor", "Shield", "ShieldAction", "ZenPoC.xcodeproj"]:
            shutil.copytree(ROOT / name, project / name)
        shutil.copyfile(HERE / "ProbeApp.swift", project / "App/ZenApp.swift")
        derived = tmp / "DerivedData"
        # Overlap boot and compilation. Both operate only on this disposable runner.
        boot = subprocess.Popen(["xcrun", "simctl", "bootstatus", device, "-b"])
        try:
            subprocess.run(["xcodebuild", "-quiet", "-project", str(project / "ZenPoC.xcodeproj"),
                            "-scheme", "ZenAcceptance", "-configuration", "Acceptance",
                            "-sdk", "iphonesimulator", "-destination", f"id={device}",
                            "-derivedDataPath", str(derived), "build"], check=True, timeout=170)
            boot.wait(timeout=90)
            if boot.returncode:
                raise RuntimeError("Simulator boot failed")
        finally:
            if boot.poll() is None:
                boot.terminate()
                boot.wait(timeout=10)
        app = derived / "Build/Products/Acceptance-iphonesimulator/ZenApp.app"
        bundle = check_bundle(app, False)
        entitlements = {}
        for f in sorted(derived.rglob("*.xcent")):
            if "Zen" in f.name:
                ent = plistlib.loads(f.read_bytes())
                entitlements[f.name] = {k: v for k, v in ent.items()
                                        if k in ("com.apple.developer.family-controls", "com.apple.security.application-groups")}
        note("builtTemporaryProbe", bundle=bundle, buildEntitlementInputs=entitlements)
        ctl("install", device, str(app), timeout=45)
        # A separate ordinary app shows whether SpringBoard actually displayed a shield.
        # Failure of the optional canary must not prevent the real authorization call.
        canary = False

        def screenshot(label):
            try:
                ctl("io", device, "screenshot", str(out / (label + ".png")), timeout=12)
            except (OSError, subprocess.SubprocessError) as err:
                note("screenshotUnavailable", label=label, error=str(err))

        def open_canary(label):
            if not canary:
                return
            try:
                ctl("launch", "--terminate-running-process", device, CANARY_ID)
                time.sleep(2)
                screenshot(label)
                note("canaryScreenshot", label=label)
            except (OSError, subprocess.SubprocessError) as err:
                note("canaryLaunchError", label=label, error=str(err))

        try:
            ctl("install", device, str(make_canary(tmp)))
            canary = True
            open_canary("canary-before")
        except (OSError, subprocess.SubprocessError) as err:
            note("canaryUnavailable", error=str(err))

        documents = Path(ctl("get_app_container", device, bundle, "data")) / "Documents"
        launched = ctl("launch", device, bundle)
        match = re.search(r": (\d+)\s*$", launched)
        pid = int(match[1]) if match else None
        note("launchedAuthorizationProbe", pid=pid)
        record = await_record(documents / "zen-authorization.json",
                              {"authorizationError", "unapproved", "sessionError", "sessionStarted"}, 40)
        alive = None
        if pid:
            try:
                os.kill(pid, 0)
                alive = True
            except ProcessLookupError:
                alive = False
        note("authorizationSample", appRecord=record, appProcessAlive=alive)
        print("Unassisted Apple authorization result:", json.dumps(record, ensure_ascii=False), flush=True)
        if not record or record["stage"] != "sessionStarted":
            screenshot("authorization-result")
            if not record:
                raise RuntimeError("The app never recorded an authorization attempt.")
            if record["stage"] == "requesting" and not alive:
                raise RuntimeError("The probe exited before recording the authorization response.")
            # A pending system request, explicit error or session admission failure
            # is an observation. No self-lock or deadline was tested in those cases.
            return

        deadline = record["deadlineUTCSeconds"]
        ctl("terminate", device, bundle)
        note("terminatedHost", deadlineUTCSeconds=deadline)
        open_canary("canary-before-deadline")
        if reboot and deadline - time.time() > 200 and time.monotonic() - started < 155:
            try:
                note("rebootRequested")
                ctl("shutdown", device, timeout=45)
                ctl("bootstatus", device, "-b", timeout=80)
                note("rebootedSimulator")
                open_canary("canary-after-reboot-before-deadline")
            except (OSError, subprocess.SubprocessError) as err:
                note("rebootUnconfirmed", error=str(err))
        while time.time() < deadline + 3:
            if time.monotonic() - started >= 490:
                note("deadlineNotReachedWithinJobBudget")
                return
            remaining = deadline + 3 - time.time()
            note("waitingWithHostTerminated", remainingSeconds=round(max(0, remaining), 1))
            time.sleep(max(0, min(25, remaining)))
        open_canary("canary-after-deadline")
        time.sleep(5)
        open_canary("canary-after-deadline-recheck")
        # Direct shield observations precede this launch. This entry never reconciles settings.
        ctl("launch", device, bundle, "--read-only")
        observation = await_record(documents / "zen-observation.json", {"observed", "observationError"}, 12)
        note("readOnlySample", appRecord=observation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reboot", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    perform(args.output, args.reboot)


if __name__ == "__main__":
    main()
