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


def make_canary(tmp, remaining):
    app = tmp / "ZenCanary.app"
    app.mkdir()
    sdk = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path")
    subprocess.run(["xcrun", "--sdk", "iphonesimulator", "swiftc", "-swift-version", "5", "-sdk", sdk,
                    "-parse-as-library", "-target", "arm64-apple-ios16.0-simulator",
                    str(HERE / "Canary.swift"), "-o", str(app / "ZenCanary")], check=True, timeout=remaining(60))
    data = {"CFBundleName": "Zen Canary", "CFBundleDisplayName": "Zen Canary", "CFBundleExecutable": "ZenCanary",
            "CFBundleIdentifier": CANARY_ID, "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
            "CFBundleShortVersionString": "1.0", "MinimumOSVersion": "16.0",
            "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "UIDeviceFamily": [1], "LSRequiresIPhoneOS": True,
            "UILaunchScreen": {}, "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False}}
    (app / "Info.plist").write_bytes(plistlib.dumps(data))
    run("codesign", "--force", "--sign", "-", str(app), timeout=remaining(10))
    return app


class Evidence:
    def __init__(self, out):
        self.out = out
        self.started = time.monotonic()
        self.report = {"events": [], "registrationMode": "actual individual authorization"}
        self.note("starting")

    def remaining(self, cap=None):
        # The workflow step has nine minutes and the job has ten. Stop in time
        # to flush this report and let the artifact-upload step run.
        left = 515 - (time.monotonic() - self.started)
        if left <= 0:
            raise TimeoutError("Probe reached the time reserved for writing results")
        return left if cap is None else min(cap, left)

    def note(self, stage, **data):
        event = {"stage": stage, "timeUTCSeconds": time.time(), **data}
        self.report["phase"] = stage
        self.report["events"].append(event)
        (self.out / "live-probe.json").write_text(json.dumps(self.report, indent=2, ensure_ascii=False) + "\n")
        print(stage, "elapsed_seconds", round(time.monotonic() - self.started, 1), flush=True)


def launch_and_sample(evidence, device, bundle, documents, filename, stages, args=(), response_window=40):
    path = documents / filename
    path.unlink(missing_ok=True)
    command = ["xcrun", "simctl", "launch", "--terminate-running-process", device, bundle, *args]
    evidence.note("launchRequested", mode=filename)
    last = None
    received_at = None
    pid = None
    with tempfile.TemporaryFile(mode="w+") as log:
        child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            while evidence.remaining() > 2:
                if path.exists():
                    current = json.loads(path.read_text())
                    if current != last:
                        last = current
                        (evidence.out / filename).write_text(json.dumps(last, indent=2, ensure_ascii=False) + "\n")
                        print("App observation:", json.dumps(last, ensure_ascii=False), flush=True)
                        evidence.note("appRecord", mode=filename, appRecord=last)
                        if received_at is None:
                            received_at = time.monotonic()
                    if last["stage"] in stages:
                        break
                if pid is None and child.poll() is not None:
                    log.seek(0)
                    message = log.read()
                    print(message, flush=True)
                    if child.returncode:
                        raise RuntimeError(f"simctl launch failed ({child.returncode}): {message}")
                    match = re.search(r": (\d+)\s*$", message)
                    pid = int(match[1]) if match else 0
                    if received_at is None:
                        received_at = time.monotonic()
                if received_at is not None and time.monotonic() - received_at >= response_window:
                    break
                time.sleep(0.5)
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
    return last, pid


def perform(evidence, reboot):
    out = evidence.out
    note = evidence.note
    remaining = evidence.remaining
    note("selectSDK", sdk=sdk_details("iphonesimulator", 27))
    with tempfile.TemporaryDirectory(prefix="zen-real-auth-") as temp:
        tmp = Path(temp)
        project = tmp / "Project"
        for name in ["App", "Config", "Shared", "Monitor", "Shield", "ShieldAction", "ZenPoC.xcodeproj"]:
            shutil.copytree(ROOT / name, project / name)
        shutil.copyfile(HERE / "ProbeApp.swift", project / "App/ZenApp.swift")
        derived = tmp / "DerivedData"
        # A generic simulator build avoids waiting for device preparation.
        # Boot afterwards so that Xcode and the cold simulator do not compete
        # for RAM on the standard runner. Keep compiler output in the job log.
        note("buildingGenericArm64Probe")
        subprocess.run(["xcodebuild", "-project", str(project / "ZenPoC.xcodeproj"),
                        "-scheme", "ZenAcceptance", "-configuration", "Acceptance",
                        "-sdk", "iphonesimulator", "-destination", "generic/platform=iOS Simulator",
                        "-derivedDataPath", str(derived), "ARCHS=arm64", "ONLY_ACTIVE_ARCH=YES",
                        "SWIFT_OPTIMIZATION_LEVEL=-Onone", "build"], check=True, timeout=remaining())
        app = derived / "Build/Products/Acceptance-iphonesimulator/ZenApp.app"
        bundle = check_bundle(app, False)
        entitlements = {}
        for f in sorted(derived.rglob("*.xcent")):
            if "Zen" in f.name:
                ent = plistlib.loads(f.read_bytes())
                entitlements[f.name] = {k: v for k, v in ent.items()
                                        if k in ("com.apple.developer.family-controls", "com.apple.security.application-groups")}
        note("builtTemporaryProbe", bundle=bundle, buildEntitlementInputs=entitlements)
        device, runtime = destination()
        note("booting", device=device, runtime=runtime)
        subprocess.run(["xcrun", "simctl", "bootstatus", device, "-b"], check=True, timeout=remaining())
        note("installingAuthorizationProbe")
        ctl("install", device, str(app), timeout=remaining())
        note("locatingDocuments")
        documents = Path(ctl("get_app_container", device, bundle, "data", timeout=remaining())) / "Documents"
        canary = False

        def screenshot(label):
            try:
                ctl("io", device, "screenshot", str(out / (label + ".png")), timeout=remaining(12))
            except (OSError, subprocess.SubprocessError) as err:
                note("screenshotUnavailable", label=label, error=str(err))

        def open_canary(label):
            if not canary:
                return
            try:
                ctl("launch", "--terminate-running-process", device, CANARY_ID, timeout=remaining(35))
                time.sleep(2)
                screenshot(label)
                note("canaryScreenshot", label=label)
            except (OSError, subprocess.SubprocessError) as err:
                note("canaryLaunchError", label=label, error=str(err))

        record, pid = launch_and_sample(evidence, device, bundle, documents, "zen-authorization.json",
                                        {"authorizationError", "unapproved", "authorized"})
        note("authorizationSample", appRecord=record, pid=pid)
        if not record or record["stage"] != "authorized":
            screenshot("authorization-result")
            if not record:
                raise RuntimeError("The probe did not record an authorization attempt")
            if record["stage"] == "requesting" and pid:
                os.kill(pid, 0)
            # A pending API request or an explicit error is a measured result.
            return

        note("authorizationApproved")
        screenshot("authorization-result")
        try:
            note("buildingCanary")
            canary_path = make_canary(tmp, remaining)
            note("installingCanary")
            ctl("install", device, str(canary_path), timeout=remaining(75))
            canary = True
            open_canary("canary-before")
        except (OSError, subprocess.SubprocessError) as err:
            note("canaryUnavailable", error=str(err))

        record, _ = launch_and_sample(evidence, device, bundle, documents, "zen-session.json",
                                      {"sessionStarted", "sessionError", "unapproved"}, ["--start"])
        note("sessionSample", appRecord=record)
        if not record or record["stage"] not in {"sessionStarted", "sessionError", "unapproved"}:
            raise RuntimeError("The start probe did not finish")
        if record["stage"] != "sessionStarted":
            screenshot("session-result")
            return

        deadline = record["deadlineUTCSeconds"]
        ctl("terminate", device, bundle, timeout=remaining(15))
        note("terminatedHost", deadlineUTCSeconds=deadline)
        open_canary("canary-before-deadline")
        if reboot and deadline - time.time() > 200 and remaining() > 345:
            try:
                note("rebootRequested")
                ctl("shutdown", device, timeout=remaining(45))
                ctl("bootstatus", device, "-b", timeout=remaining(100))
                note("rebootedSimulator")
                open_canary("canary-after-reboot-before-deadline")
            except (OSError, subprocess.SubprocessError) as err:
                note("rebootUnconfirmed", error=str(err))
        while time.time() < deadline + 3:
            if remaining() < 18:
                note("deadlineNotReachedWithinJobBudget")
                return
            until_deadline = deadline + 3 - time.time()
            note("waitingWithHostTerminated", remainingSeconds=round(max(0, until_deadline), 1))
            time.sleep(max(0, min(25, until_deadline, remaining() - 15)))
        open_canary("canary-after-deadline")
        time.sleep(5)
        open_canary("canary-after-deadline-recheck")
        # Direct shield observations precede this launch. This entry never reconciles settings.
        observation, _ = launch_and_sample(evidence, device, bundle, documents, "zen-observation.json",
                                           {"observed", "observationError"}, ["--read-only"], 12)
        note("readOnlySample", appRecord=observation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reboot", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    evidence = Evidence(args.output)
    try:
        perform(evidence, args.reboot)
    except Exception as error:
        evidence.note("error", during=evidence.report["phase"], error=str(error))
        raise


if __name__ == "__main__":
    main()
