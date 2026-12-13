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


def inspect_device_owner(evidence, tmp, device):
    # Device capability in a plain simulator process is separate from an
    # installed app's authorization result. Failure must not block XCTest.
    try:
        sdk = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path", timeout=evidence.remaining(20))
        executable = tmp / "ZenDeviceOwnerCapability"
        run("xcrun", "--sdk", "iphonesimulator", "swiftc", "-swift-version", "5", "-sdk", sdk,
            "-target", "arm64-apple-ios16.0-simulator", str(HERE / "DeviceOwnerCapability.swift"),
            "-o", str(executable), timeout=evidence.remaining(35))
        run("codesign", "--force", "--sign", "-", str(executable), timeout=evidence.remaining(10))
        record = json.loads(ctl("spawn", device, str(executable), timeout=evidence.remaining(20)))
        if not isinstance(record, dict) or type(record.get("available")) is not bool or record.get("scope") != "simulator-process":
            raise ValueError("Unexpected device authentication diagnostic")
        (evidence.out / "zen-device-owner.json").write_text(json.dumps(record, indent=2) + "\n")
        evidence.note("localAuthenticationCapability", scope="simulator-process", deviceOwnerAuthentication=record)
    except (OSError, ValueError, subprocess.SubprocessError, TimeoutError) as error:
        evidence.note("localAuthenticationCapabilityUnobserved", error=str(error))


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
        # Stop in time to flush observations and collect XCTest attachments.
        budget = int(os.environ.get("ZEN_PROBE_SECONDS", "515"))
        left = budget - (time.monotonic() - self.started)
        if left <= 0:
            raise TimeoutError("Probe reached the time reserved for writing results")
        return left if cap is None else min(cap, left)

    def note(self, stage, **data):
        event = {"stage": stage, "timeUTCSeconds": time.time(), **data}
        self.report["phase"] = stage
        self.report["events"].append(event)
        (self.out / "live-probe.json").write_text(json.dumps(self.report, indent=2, ensure_ascii=False) + "\n")
        print(stage, "elapsed_seconds", round(time.monotonic() - self.started, 1), flush=True)


def launch_and_sample(evidence, device, bundle, documents, filename, stages, args=(), response_window=90):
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


def sample_consent(evidence, driver, derived, device, bundle, request_passcode, minimal=False):
    """XCTest owns the single launch. Observe the app's real API results independently."""
    auth_file = "zen-authorization.json"
    session_file = "zen-session.json"
    result = {}
    documents = None
    locate_error = None
    runner = driver.start(derived, device, evidence.out, request_passcode=request_passcode, minimal=minimal)
    evidence.note("screenTimeConsentTestStarted")
    finished_at = None
    approved_at = None
    try:
        while evidence.remaining() > 12:
            if documents is None:
                try:
                    path = subprocess.run(["xcrun", "simctl", "get_app_container", device, bundle, "data"],
                                          capture_output=True, text=True, timeout=evidence.remaining(45))
                    if path.returncode == 0 and path.stdout.strip():
                        documents = Path(path.stdout.strip()) / "Documents"
                    else:
                        locate_error = path.stderr.strip()
                except subprocess.TimeoutExpired as err:
                    locate_error = str(err)
            if documents is not None:
                for name in (auth_file, session_file):
                    path = documents / name
                    if path.exists():
                        sample = json.loads(path.read_text())
                        if sample != result.get(name):
                            result[name] = sample
                            (evidence.out / name).write_text(json.dumps(sample, indent=2) + "\n")
                            evidence.note("appRecord", mode=name, appRecord=sample)
                            if name == auth_file and sample["stage"] == "authorized":
                                approved_at = time.monotonic()
            if runner.poll() is not None:
                finished_at = finished_at or time.monotonic()
                if session_file in result and result[session_file]["stage"] in {"sessionStarted", "sessionError", "unapproved", "needsAppSelection"}:
                    break
                if time.monotonic() - finished_at >= (12 if approved_at else 4):
                    break
            elif approved_at and time.monotonic() - approved_at >= 35:
                break
            time.sleep(0.75)
    finally:
        if runner.poll() is None:
            runner.terminate()
            try:
                runner.wait(timeout=4)
            except subprocess.TimeoutExpired:
                runner.kill()
                runner.wait(timeout=2)
        evidence.note("consentTestExited", returncode=runner.returncode, containerError=locate_error if not documents else None)
        try:
            driver.collect(evidence.out, timeout=max(1, int(evidence.remaining(8))))
        except Exception as err:
            evidence.note("consentAttachmentsUnavailable", error=str(err))
    if request_passcode:
        log = (evidence.out / "consent-xctest.log").read_text(errors="replace")
        manifest = evidence.out / "consent-attachments" / "manifest.json"
        tapped = "ZEN_ALLOW_WITH_PASSCODE_TAP" in log or (
            manifest.exists() and "after-allow-with-passcode-screen" in manifest.read_text())
        evidence.note("passcodeButtonObserved", tapped=tapped, uiTestExit=runner.returncode)
        if not tapped or runner.returncode != 0:
            try:
                ctl("io", device, "screenshot", str(evidence.out / "end-of-probe.png"),
                    timeout=evidence.remaining(8))
            except (OSError, subprocess.SubprocessError, TimeoutError) as error:
                evidence.note("finalScreenshotUnavailable", error=str(error))
            raise RuntimeError("The UI test did not complete the observed Allow with Passcode step. See the UI attachments.")
    return result.get(auth_file), result.get(session_file), documents


def terminate_host(evidence, device, bundle, pid):
    stopped = subprocess.run(["xcrun", "simctl", "terminate", device, bundle], capture_output=True,
                             text=True, timeout=evidence.remaining(15))
    if stopped.returncode == 0:
        return "simctl terminate"
    if isinstance(pid, int) and pid > 0:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return "already stopped after UI test; recorded simulator host PID absent"
    raise RuntimeError(f"Could not verify termination of the host: {stopped.stderr.strip()}")


def perform(evidence, reboot, screen_time_continue=False, request_passcode=False, minimal=False):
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
        # Preserve the historical consent-sheet title only in this isolated probe.
        probe_info = project / "Config/ZenApp-Info.plist"
        metadata = plistlib.loads(probe_info.read_bytes())
        metadata["CFBundleDisplayName"] = "Zen PoC"
        probe_info.write_bytes(plistlib.dumps(metadata))
        derived = tmp / "DerivedData"
        scheme = "ZenAcceptance"
        action = "build"
        if screen_time_continue:
            from consent import driver
            scheme = driver.prepare(project)
            action = "build-for-testing"
        # A generic simulator build avoids waiting for device preparation.
        # Boot afterwards so that Xcode and the cold simulator do not compete
        # for RAM on the standard runner. Keep compiler output in the job log.
        note("buildingGenericArm64Probe")
        subprocess.run(["xcodebuild", "-project", str(project / "ZenPoC.xcodeproj"),
                        "-scheme", scheme, "-configuration", "Acceptance",
                        "-sdk", "iphonesimulator", "-destination", "generic/platform=iOS Simulator",
                        "-derivedDataPath", str(derived), "ARCHS=arm64", "ONLY_ACTIVE_ARCH=YES",
                        "SWIFT_OPTIMIZATION_LEVEL=-Onone", action], check=True, timeout=remaining())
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

        session = None
        if screen_time_continue:
            if request_passcode and not minimal:
                inspect_device_owner(evidence, tmp, device)
            record, session, documents = sample_consent(evidence, driver, derived, device, bundle, request_passcode, minimal)
            pid = record.get("pid") if record else None
        else:
            note("installingAuthorizationProbe")
            ctl("install", device, str(app), timeout=remaining())
            note("locatingDocuments")
            documents = Path(ctl("get_app_container", device, bundle, "data", timeout=remaining())) / "Documents"
            record, pid = launch_and_sample(evidence, device, bundle, documents, "zen-authorization.json",
                                            {"authorizationError", "unapproved", "authorized"})
        note("authorizationSample", appRecord=record, pid=pid)
        if not record or record["stage"] != "authorized":
            screenshot("authorization-result")
            if not record:
                raise RuntimeError("The probe did not record an authorization attempt")
            if record["stage"] == "requesting" and pid and not screen_time_continue:
                os.kill(pid, 0)
            # A pending API request or an explicit error is a measured result.
            return

        note("authorizationApproved")
        if minimal:
            return
        if not screen_time_continue:
            screenshot("authorization-result")
        if screen_time_continue and (not session or session["stage"] != "sessionStarted"):
            note("sessionSample", appRecord=session)
            screenshot("session-result")
            if not session or session["stage"] == "startingSession":
                raise RuntimeError("The independently requested session has no terminal API result")
            return
        try:
            note("buildingCanary")
            canary_path = make_canary(tmp, remaining)
            note("installingCanary")
            ctl("install", device, str(canary_path), timeout=remaining(75))
            canary = True
            if not screen_time_continue:
                open_canary("canary-before")
        except (OSError, subprocess.SubprocessError, TimeoutError) as err:
            note("canaryUnavailable", error=str(err))

        if screen_time_continue:
            record = session
        else:
            record, _ = launch_and_sample(evidence, device, bundle, documents, "zen-session.json",
                                          {"sessionStarted", "sessionError", "unapproved", "needsAppSelection"}, ["--start"])
        note("sessionSample", appRecord=record)
        if not record or record["stage"] not in {"sessionStarted", "sessionError", "unapproved", "needsAppSelection"}:
            raise RuntimeError("The start probe did not finish")
        if record["stage"] != "sessionStarted":
            screenshot("session-result")
            return

        deadline = record["deadlineUTCSeconds"]
        termination = terminate_host(evidence, device, bundle, record.get("pid"))
        note("terminatedHost", method=termination, deadlineUTCSeconds=deadline)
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
    parser.add_argument("--screen-time-continue", action="store_true",
                        help="Use the simulator UI test to tap Continue once on the Zen Screen Time prompt")
    parser.add_argument("--request-passcode", action="store_true",
                        help="Also tap Allow with Passcode on the identified Screen Time page of the disposable simulator")
    parser.add_argument("--minimal", action="store_true", help="Isolate Screen Time from the picker and LocalAuthentication")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    evidence = Evidence(args.output)
    try:
        perform(evidence, args.reboot, args.screen_time_continue or args.request_passcode or args.minimal,
                args.request_passcode or args.minimal, args.minimal)
    except Exception as error:
        evidence.note("error", during=evidence.report["phase"], error=str(error))
        raise


if __name__ == "__main__":
    main()
