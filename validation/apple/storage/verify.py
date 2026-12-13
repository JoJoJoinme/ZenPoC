"""Probe the real group container and DeviceActivity date APIs in an isolated simulator."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from check import ROOT, check_bundle, sdk_details
from ci_simulator import destination, MODEL


def ctl(*args, timeout=45, env=None):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True, env=env, timeout=timeout).strip()


def build(root, version, source="StorageProbe.swift", monitor=None):
    project = root / "Project"
    if not project.exists():
        for folder in ("App", "Config", "Shared", "Monitor", "Shield", "ShieldAction", "ZenPoC.xcodeproj"):
            shutil.copytree(ROOT / folder, project / folder)
        shutil.copyfile(HERE / source, project / "App/ZenApp.swift")
        if monitor:
            shutil.copyfile(HERE / monitor, project / "Monitor/ZenMonitor.swift")
    derived = root / "DerivedData"
    subprocess.run(["xcodebuild", "-project", str(project / "ZenPoC.xcodeproj"), "-scheme", "ZenAcceptance",
                    "-configuration", "Acceptance", "-sdk", "iphonesimulator", "-destination",
                    "generic/platform=iOS Simulator", "-derivedDataPath", str(derived), "ARCHS=arm64",
                    "ONLY_ACTIVE_ARCH=YES", f"CURRENT_PROJECT_VERSION={version}", "build"],
                   check=True, timeout=240)
    app = derived / "Build/Products/Acceptance-iphonesimulator/ZenApp.app"
    bundle = check_bundle(app, False, channel="internal")
    info = plistlib.loads((app / "Info.plist").read_bytes())
    if info["CFBundleVersion"] != str(version):
        raise ValueError("Unexpected probe build")
    copy = root / str(version) / app.name
    shutil.copytree(app, copy, symlinks=True)
    return copy, bundle, info["ZenAppGroup"]


def validate_dates(rows):
    labels = {"leap", "year"} | {f"{zone}-{number}" for zone in
             ("America/New_York", "Australia/Lord_Howe", "Europe/Berlin") for number in (1, 2)}
    keys = {(label, seconds, kind) for label in labels for seconds in (300, 960, 1800, 3600, 5400, 7200)
            for kind in ("primary", "backup")}
    observed = {(row["label"], row["duration"], row["kind"]): row for row in rows}
    if set(observed) != keys or len(rows) != len(keys):
        raise ValueError("Incomplete date set")
    for key, row in observed.items():
        primary = observed[(*key[:2], "primary")]
        length = row["windowEnd"] - row["windowStart"]
        if (row["matches"] is not True or row["warningSeconds"] != 30
                or abs(row["windowStart"] - row["returnedStart"]) >= 1
                or abs(row["windowEnd"] - row["returnedEnd"]) >= 1
                or (key[2] == "primary" and not max(960, key[1]) <= length < max(960, key[1]) + 1)
                or (key[2] == "backup" and (row["windowStart"] != primary["windowEnd"] + 45 or length != 960))):
            raise ValueError(f"Unexpected nextInterval for {key}: {row}")


def perform(out, root):
    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    nonce = str(uuid4())
    results = {"scope": "No authorization, no sessions, no OS restrictions", "events": [],
               "sdk": sdk_details("iphonesimulator", 27)}

    def event(name, **facts):
        item = dict(step=name, elapsed=round(time.monotonic() - started, 1), **facts)
        results["events"].append(item)
        print(item, flush=True)
        (out / "storage.json").write_text(json.dumps(results, indent=2) + "\n")

    event("prepareBuilds")
    old, bundle, group = build(root, 41)
    new, new_id, new_group = build(root, 42)
    if (bundle, group) != (new_id, new_group):
        raise ValueError("Changed identity between builds")
    _, runtime = destination()
    # Only this brand-new device is used. Never manipulate an existing ledger.
    device = ctl("create", "ZenStorage-" + nonce[:8], MODEL, runtime)
    event("newSimulator", runtime=runtime, bundle=bundle, group=group)
    problems = []

    def observe(step, version, expected_flag):
        env = dict(os.environ, SIMCTL_CHILD_ZEN_STORAGE_STEP=step, SIMCTL_CHILD_ZEN_STORAGE_NONCE=nonce)
        response = ctl("launch", "--terminate-running-process", device, bundle, timeout=260, env=env)
        pid = int(response.split(":")[-1].strip())
        container = Path(ctl("get_app_container", device, bundle, "data", timeout=65))
        report = container / "Documents" / f"zen-storage-{step}.json"
        for _ in range(280):
            if report.is_file():
                break
            time.sleep(0.25)
        data = json.loads(report.read_text())
        (out / (step + ".json")).write_text(json.dumps(data, indent=2) + "\n")
        if (data["step"], data["nonce"], data["pid"], data["version"]) != (step, nonce, pid, str(version)):
            raise ValueError("Stale simulator report")
        if step == "write":
            try:
                validate_dates(data["dates"])
                event("dateWindows", matched=len(data["dates"]))
            except ValueError as exc:
                problems.append(str(exc))
                event("dateWindowError", reason=str(exc))
        event(step, version=version, status=data.get("status"), reason=data.get("reason"),
              excludedFromBackup=data.get("excludedFromBackup"), flagBytes=data.get("flagBytes"))
        if (data.get("status") != "matched" or data.get("group") != group or data.get("flagBytes") != expected_flag):
            raise ValueError(f"Shared container verification failed at {step}")
        if data.get("excludedFromBackup") is not True:
            problems.append(f"Excluded-from-backup attribute missing at {step}")

    try:
        ctl("bootstatus", device, "-b", timeout=260)
        event("install")
        ctl("install", device, str(old), timeout=330)
        observe("write", 41, 0)
        ctl("terminate", device, bundle)
        event("upgradeInPlace")
        ctl("install", device, str(new), timeout=180)
        observe("update", 42, 0)
        observe("retire", 42, 1)
        ctl("shutdown", device, timeout=70)
        event("simulatorStopped")
        ctl("bootstatus", device, "-b", timeout=235)
        event("simulatorBooted")
        observe("recover", 42, 0)
        if problems:
            raise ValueError(problems)
        event("passed")
    except Exception as exc:
        event("failed", error=str(exc))
        raise
    finally:
        # The simulator was created for this trial only. CI discards its VM.
        if not os.environ.get("GITHUB_ACTIONS"):
            subprocess.run(["xcrun", "simctl", "delete", device], timeout=75, check=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zen-storage-") as path:
        perform(opts.output.resolve(), Path(path))
