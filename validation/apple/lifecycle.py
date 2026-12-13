"""Cold starts of the installed, unmodified app on an empty CI simulator.

No Screen Time permission, app selection, managed policy or session is
synthesized. The app's own interval report is also our persistence marker.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def verify_lifecycle(device, bundle, original_pid, out, validate_windows, *, reboot=True):
    out = Path(out)
    report = {
        "scope": "Simulator without an active Zen session",
        "physicalDeviceReboot": False,
        "registration": "notRequested", "events": [],
    }
    started = time.monotonic()

    def event(name, **details):
        details.update(stage=name, elapsedSeconds=round(time.monotonic() - started, 2))
        report["events"].append(details)
        (out / "lifecycle.json").write_text(json.dumps(report, indent=2) + "\n")
        print("Lifecycle", details, flush=True)

    def ctl(*cmd, timeout=30):
        return subprocess.check_output(["xcrun", "simctl", *cmd], timeout=timeout, text=True).strip()

    def marker_path():
        return Path(ctl("get_app_container", device, bundle, "data")) / "Documents" / "zen-intervals.json"

    def assert_persisted(digest, stage):
        actual = hashlib.sha256(marker.read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError("The app's on-disk interval report changed before relaunch")
        event(stage, sha256=actual)

    def launch(test_name, *flags):
        result = ctl("launch", device, bundle, "--check-intervals", *flags, timeout=280)
        pid = int(result.split(":")[-1].strip())
        record = marker
        for _ in range(80):
            if record.exists():
                current = record.read_bytes()
                data = json.loads(current)
                if data["pid"] == pid and hashlib.sha256(current).hexdigest() != previous:
                    break
            time.sleep(0.25)
        else:
            raise RuntimeError("Did not observe a new per-process interval report")
        validate_windows(data, pid)
        (out / f"intervals-{test_name}.json").write_bytes(current)
        time.sleep(5)
        os.kill(pid, 0)
        ctl("io", device, "screenshot", str(out / f"{test_name}.png"))
        digest = hashlib.sha256(current).hexdigest()
        event(test_name, fresh=True, matchedWindows=12, sha256=digest)
        return digest

    event("started")
    try:
        # Keep the verified path across the restart. Relaunch must still
        # produce a fresh report at exactly this path from the new PID.
        marker = marker_path()
        data = marker.read_bytes()
        validate_windows(json.loads(data), original_pid)
        previous = hashlib.sha256(data).hexdigest()
        event("installed", sha256=previous)
        ctl("terminate", device, bundle)
        assert_persisted(previous, "terminated")
        previous = launch("after-terminate", "--show-setup", "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN")
        if reboot:
            ctl("shutdown", device, timeout=55)
            event("simulatorStopped")
            ctl("bootstatus", device, "-b", timeout=225)
            event("bootstatusCompleted")
            assert_persisted(previous, "simulatorBooted")
            previous = launch("after-simulator-boot", "--show-help", "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN")
    except Exception as error:
        event("incomplete", error=str(error))
        raise
    event("complete")
