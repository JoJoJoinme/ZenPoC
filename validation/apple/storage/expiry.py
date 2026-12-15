"""Call the product monitor code against real simulator stores after a synthetic deadline."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4

from verify import check_bundle, ctl, destination, MODEL, ROOT, sdk_details

HERE = Path(__file__).resolve().parent
OFFSETS = {"ended": 0.4, "warning": 15, "backup": 45}
REQUEST = dict(active=True, category="all", domains="all", filter="all", automaticTime="true", denyRemoval="true")
CLEAR = dict(active=False, category="unset", domains="unset", filter="unset", automaticTime="unset", denyRemoval="unset")


def build(work, trial, bundle, group):
    project = work / "project"
    for name in ("App", "Config", "Shared", "Monitor", "Shield", "ShieldAction", "ZenPoC.xcodeproj"):
        shutil.copytree(ROOT / name, project / name)
    source = (HERE / "DeadlineProbe.swift").read_text().replace("__TRIAL__", trial)
    monitor = (project / "Monitor/ZenMonitor.swift").read_text()
    (project / "App/ZenApp.swift").write_text(source + "\n" + monitor)
    derived = work / "DerivedData"
    subprocess.run(["xcodebuild", "-project", str(project / "ZenPoC.xcodeproj"), "-scheme", "ZenAcceptance",
                    "-configuration", "Acceptance", "-sdk", "iphonesimulator", "-destination",
                    "generic/platform=iOS Simulator", "-derivedDataPath", str(derived), "ARCHS=arm64",
                    "ONLY_ACTIVE_ARCH=YES", "ZEN_BUNDLE_ID=" + bundle, "ZEN_APP_GROUP=" + group, "build"],
                   check=True, timeout=270)
    app = derived / "Build/Products/Acceptance-iphonesimulator/ZenApp.app"
    assert check_bundle(app, False, expected_id=bundle, expected_group=group, channel="internal") == bundle
    return app


def perform(out, scratch, route, ready=False):
    assert not ready or route == "backup"
    out.mkdir(parents=True, exist_ok=True)
    trial = uuid4().hex[:10]
    bundle = "dev.zenpoc.expiry.x" + trial
    group = "group." + bundle
    body = {"trial": trial, "bundle": bundle, "model": MODEL, "route": route, "prelaunchObserver": ready, "physicalDevice": False,
            "authorizationRequested": False, "systemWake": False, "actualSession": False, "registration": False,
            "scope": "Synthetic expired ledger, no tokens. Real simulator store. Explicit monitor call in a test app.",
            "monitorSHA256": hashlib.sha256((ROOT / "Monitor/ZenMonitor.swift").read_bytes()).hexdigest(),
            "sdk": sdk_details("iphonesimulator", 27), "events": []}
    started = time.monotonic()

    def log(stage, **items):
        row = {"stage": stage, "elapsed": round(time.monotonic() - started, 4), **items}
        body["events"].append(row)
        (out / "expiry.json").write_text(json.dumps(body, indent=2) + "\n")
        print(row, flush=True)

    def launch(step, not_before=None):
        nonce = str(uuid4())
        env = dict(os.environ, SIMCTL_CHILD_ZEN_DEADLINE_NONCE=nonce, SIMCTL_CHILD_ZEN_DEADLINE_STEP=step)
        if not_before is not None:
            env["SIMCTL_CHILD_ZEN_INJECT_NOT_BEFORE"] = str(not_before)
        line = ctl("launch", "--terminate-running-process", device, bundle, env=env, timeout=215)
        pid = int(line.split(":")[-1].strip())
        path = folder / "Documents" / ("expiry-" + nonce + ".json")
        extra = max(0, int(not_before - time.time())) if not_before is not None else 0
        for _ in range(220 + 4 * extra):
            if path.is_file():
                break
            time.sleep(.25)
        snapshot = json.loads(path.read_text())
        log(step, **snapshot)
        assert (snapshot["trial"], snapshot["pid"], snapshot["step"], snapshot["nonce"]) == (trial, pid, step, nonce)
        assert snapshot["authorization"] == "Not Determined" and snapshot["bundle"] == bundle
        return snapshot

    log("building")
    app = build(scratch, trial, bundle, group)
    _, runtime = destination()
    device = ctl("create", "ZenExpiry-" + trial, MODEL, runtime)
    assert len(device) == 36
    try:
        log("created", runtime=runtime)
        ctl("bootstatus", device, "-b", timeout=255)
        ctl("install", device, str(app), timeout=305)
        folder = Path(ctl("get_app_container", device, bundle, "data", timeout=200))
        warm = launch("warm")
        assert warm["phaseAfter"] == "IDLE" and warm["sessionsAfter"] == 0
        seed = launch("seed")
        assert seed["tokens"] == 0 and seed["after"] == REQUEST
        assert 300 <= seed["deadline"] - seed["start"] < 301
        ctl("terminate", device, bundle, timeout=135)
        log("terminated", pid=seed["pid"])
        ctl("shutdown", device, timeout=105)
        log("stopped")
        ctl("bootstatus", device, "-b", timeout=245)
        log("rebooted")
        inspect = launch("inspect")
        assert inspect["id"] == seed["id"] and inspect["finished"] < seed["deadline"]
        assert inspect["before"] == inspect["after"] == REQUEST
        ctl("terminate", device, bundle, timeout=135)
        target = seed["deadline"] + OFFSETS[route]
        log("waiting", target=target)
        while not ready and time.time() < target:
            time.sleep(max(0, min(8, target - time.time())))
        injected = launch(route, target if ready else None)
        if ready:
            assert injected["processReadyAt"] < target <= injected["injectedAt"]
        assert injected["before"] == REQUEST and injected["after"] == CLEAR
        assert injected["id"] == seed["id"] and injected["phaseBefore"] == "RECOVERING"
        assert injected["injectedAt"] >= seed["deadline"] + int(OFFSETS[route])
        verify = launch("verify")
        assert verify["before"] == verify["after"] == CLEAR
        for row in (injected, verify):
            assert row["sessionsAfter"] == 0 and row["phaseAfter"] == "UNLOCKED"
            assert any("EXPIRED clock=" in s for s in row["events"])
        assert len({x["pid"] for x in (warm, seed, inspect, injected, verify)}) == 5
        log("complete", delayToCleanup=round(injected["finished"] - seed["deadline"], 4))
    finally:
        ctl("delete", device, timeout=100)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--route", choices=OFFSETS, required=True)
    parser.add_argument("--ready", action="store_true", help="Prelaunch the simulator observer for the backup control")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zen-expiry-") as tmp:
        perform(args.out, Path(tmp), args.route, args.ready)
