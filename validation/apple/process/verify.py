"""A timed simulator group experiment. Only the processes, storage and clocks are real."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from check import ROOT, sdk_details
from ci_simulator import MODEL, destination
from storage.verify import ctl

FAKES = ROOT / "validation/host/src"
MODULES = {"ManagedSettings": "LabSettings", "FamilyControls": "LabPermission", "DeviceActivity": "LabActivity"}


def checked(*cmd):
    subprocess.run(cmd, check=True, timeout=120)


def compile_lab(work, sdk, group, channel=None):
    if channel not in (None, "release", "internal") or not group.startswith("group.dev.zenpoc.lab.x"):
        raise ValueError("Invalid simulator lab configuration")
    base = ["xcrun", "--sdk", "iphonesimulator", "swiftc", "-target", "arm64-apple-ios16.0-simulator",
            "-swift-version", "5", "-sdk", sdk, "-I", str(work), "-parse-as-library"]
    objects = []
    for source, module in {"AuditIO": "AuditIO", **MODULES}.items():
        source_path = FAKES / (source + ".swift")
        if channel and module == "LabPermission":
            source_path = HERE / "PickerFixture.swift"
        obj = work / (module + ".o")
        checked(*base, "-module-name", module, "-emit-module", "-emit-module-path",
                str(work / (module + ".swiftmodule")), "-emit-object", str(source_path), "-o", str(obj))
        objects.append(str(obj))
    substitutions = [flag for name, module in MODULES.items() for flag in ("-module-alias", f"{name}={module}")]
    apps = {}
    entitlements = work / "Lab.entitlements"
    entitlements.write_bytes(plistlib.dumps({"com.apple.security.application-groups": [group]}))
    targets = [("Writer", "App/SessionModel.swift"), ("Reader", "Monitor/ZenMonitor.swift")]
    if channel:
        targets = [("UI", "App/SessionModel.swift")]
    for role, entry in targets:
        binary = "ZenLab" + role
        bundle = group.removeprefix("group.") + "." + role.lower()
        path = work / (binary + ".app")
        path.mkdir()
        options = ["-D", "ZEN_MONITOR"] if role == "Reader" else []
        additional = [HERE / "Replay.swift"]
        if channel:
            additional = [ROOT / "App/SimulatorChecks.swift", ROOT / "App/ZenApp.swift"]
            if channel == "internal":
                options = ["-D", "ZEN_ACCEPTANCE"]
        checked(*base, *substitutions, "-D", "ZEN_LAB", *options, "-module-name", binary,
                *map(str, sorted((ROOT / "Shared").glob("*.swift"))), str(ROOT / entry), *map(str, additional),
                *objects, "-o", str(path / binary))
        links = subprocess.check_output(["xcrun", "otool", "-L", str(path / binary)], text=True, timeout=40)
        if any(name + ".framework/" in links for name in MODULES):
            raise RuntimeError("Simulated services unexpectedly link to a real Screen Time framework")
        info = {"CFBundleName": binary, "CFBundleDisplayName": "Lab " + role,
                "CFBundleExecutable": binary, "CFBundleIdentifier": bundle,
                "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
                "MinimumOSVersion": "16.0", "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
                "LSRequiresIPhoneOS": True, "UIDeviceFamily": [1], "UILaunchScreen": {},
                "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False},
                "ZenAppGroup": group}
        (path / "Info.plist").write_bytes(plistlib.dumps(info))
        checked("codesign", "--force", "--sign", "-", "--entitlements", str(entitlements), str(path))
        apps[role] = (bundle, path)
    return apps


def experiment(out, root, trigger):
    start = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    sdk = sdk_details("iphonesimulator", 27)
    group = "group.dev.zenpoc.lab.x" + uuid4().hex[:12]
    report = {"sdk": sdk, "model": "iPhone 16 Pro", "trigger": trigger,
              "scope": "Two simulator apps. Test doubles provide authorization, monitor registry and all settings.",
              "physicalDevice": False, "actualScreenTime": False, "systemWake": False,
              "events": []}
    device = None

    def note(stage, **extra):
        row = dict(stage=stage, elapsed=round(time.monotonic() - start, 3), **extra)
        print(row, flush=True)
        report["events"].append(row)
        (out / "process.json").write_text(json.dumps(report, indent=2) + "\n")

    def launch(role, step):
        bundle = apps[role][0]
        nonce = str(uuid4())
        env = dict(os.environ, SIMCTL_CHILD_ZEN_LAB_STEP=step, SIMCTL_CHILD_ZEN_LAB_ID=nonce)
        result = ctl("launch", "--terminate-running-process", device, bundle, timeout=230, env=env)
        pid = int(result.split(":")[-1].strip())
        if role not in homes:
            homes[role] = Path(ctl("get_app_container", device, bundle, "data", timeout=85))
        record = homes[role] / "Documents" / ("zen-lab-" + nonce + ".json")
        for _ in range(220):
            if record.is_file():
                break
            time.sleep(0.25)
        if not record.is_file():
            ctl("io", device, "screenshot", str(out / "missing.png"), timeout=30)
            raise RuntimeError(f"No {step} observation")
        observation = json.loads(record.read_text())
        if (observation.get("step"), observation.pop("nonce", None), observation.get("bundle"),
            observation.get("pid")) != (step, nonce, bundle, pid):
            raise RuntimeError("Stale lab result")
        note(step, **observation)
        if observation.get("ok") is not True or observation.get("simulatedSettings") is not True:
            raise RuntimeError(f"Simulator probe could not finish {step}")
        return observation

    def active(row):
        if (row["phase"] != "LOCKED" or row["sessions"] != 1 or row["registered"] != 2
                or row["remaining"] <= 0 or not row["denyRemoval"] or not row["automaticTime"]
                or row["shield"] != "allExcept" or row["allow"] != ["First", "Second"]
                or not row["excludedFromBackup"]):
            raise RuntimeError("Expected one unexpired strict fixture")

    def cleared(row):
        if (row["phase"] != "UNLOCKED" or row["sessions"] != 0 or row["denyRemoval"]
                or row["automaticTime"] or row["shield"] != "none"):
            raise RuntimeError("The injected event did not release all simulated settings")

    homes = {}
    try:
        note("building")
        apps = compile_lab(root, sdk["sdkPath"], group)
        _, runtime = destination()
        device = ctl("create", "ZenTimedLab-" + group[-6:], MODEL, runtime)
        note("created", runtime=runtime)
        ctl("bootstatus", device, "-b", timeout=250)
        for role in ("Writer", "Reader"):
            ctl("install", device, str(apps[role][1]), timeout=310)
            warm = launch(role, "warm-" + role.lower())
            if warm["sessions"] or warm["shield"] != "none" or warm["phase"] != "IDLE":
                raise RuntimeError("Expected empty lab fixtures")
            ctl("terminate", device, apps[role][0], timeout=60)
        if homes["Writer"] == homes["Reader"]:
            raise RuntimeError("The two test apps share a private document directory")
        note("independentContainers")
        armed = launch("Writer", "begin")
        active(armed)
        deadline = armed["deadline"]
        if not 300 <= deadline - armed["start"] < 301:
            raise RuntimeError("Incorrect initial duration")
        ctl("terminate", device, apps["Writer"][0], timeout=55)
        note("writerTerminated", pid=armed["pid"])
        ctl("shutdown", device, timeout=100)
        note("simulatorStopped")
        ctl("bootstatus", device, "-b", timeout=245)
        note("simulatorBooted")
        prior = launch("Reader", "before-deadline")
        active(prior)
        if prior["deadline"] != deadline or prior["start"] != armed["start"]:
            raise RuntimeError("The reader did not recover the original record")
        target = deadline + {"primary": 0.3, "warning": 15, "backup": 45}[trigger]
        note("waitingForInjectedEvent", target=target, secondsRemaining=round(target - time.time(), 3))
        while time.time() < target:
            time.sleep(max(0, min(10, target - time.time())))
        observed = launch("Reader", "inject-" + trigger)
        cleared(observed)
        if observed["started"] < deadline or observed["before"] != "RECOVERING":
            raise RuntimeError("No read-only overdue session was seen before manual injection")
        verified = launch("Reader", "verify-release")
        cleared(verified)
        if verified["pid"] == observed["pid"] or verified["before"] != "UNLOCKED":
            raise RuntimeError("Could not verify cleanup from a new process")
        note("passed", writerRelaunchedAfterArm=False, deadline=deadline,
             eventInvokedByHarness=True, observationOffsetSeconds=round(observed["finished"] - deadline, 3),
             beforeDeadlineSeconds=round(deadline - prior["finished"], 3))
    except Exception as exc:
        note("failed", reason=str(exc))
        raise
    finally:
        if device and not os.environ.get("GITHUB_ACTIONS"):
            subprocess.run(["xcrun", "simctl", "delete", device], timeout=90, check=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--trigger", choices=("primary", "warning", "backup"), default="primary")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zen-simulator-process-") as tmp:
        experiment(args.output.resolve(), Path(tmp), args.trigger)
