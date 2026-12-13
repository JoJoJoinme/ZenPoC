"""Measure DeviceActivity schedule representations across UTC calendar boundaries."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import uuid4

from verify import build, ctl, destination, MODEL, sdk_details


def compare(data):
    expected = {"leap", "leap-end", "second-year"} | {
        f"month-{month}-day-{day}" for month in range(1, 13) for day in (1, 16)}
    keys = {(d, seconds, kind) for d in expected for seconds in (300, 960, 1800, 3600, 5400, 7200)
            for kind in ("primary", "backup")}
    failures = Counter()
    methods = {"production", "utc", "east6", "west6", "east8"}
    for row in data["rows"]:
        keys.remove((row["day"], row["seconds"], row["window"]))
        if {s["method"] for s in row["checks"]} != methods or len(row["checks"]) != len(methods):
            raise ValueError("Missing representation")
        for check in row["checks"]:
            agrees = abs(check["start"] - row["start"]) < 1 and abs(check["end"] - row["end"]) < 1
            if check["matched"] != agrees or check["warning"] != 30:
                raise ValueError("Inconsistent timing check")
            if not agrees:
                failures[check["method"]] += 1
    if keys:
        raise ValueError("Missing dates")
    return {"numberOfWindows": len(data["rows"]), "mismatches": {k: failures[k] for k in sorted(methods)}}


def perform(out, root, diagnostic):
    out.mkdir(parents=True, exist_ok=True)
    info = {"sdk": sdk_details("iphonesimulator", 27), "diagnostic": diagnostic, "observations": []}
    app, bundle, _ = build(root, 43, source="CalendarProbe.swift")
    _, runtime = destination()
    device = ctl("create", "ZenCalendar-" + str(uuid4())[:8], MODEL, runtime)
    info["runtime"] = runtime
    try:
        ctl("bootstatus", device, "-b", timeout=280)
        ctl("install", device, str(app), timeout=320)
        for name, zone in (("default", None), ("shanghai", "Asia/Shanghai"), ("new-york", "America/New_York")):
            nonce = str(uuid4())
            env = dict(os.environ, SIMCTL_CHILD_ZEN_DATES_ID=nonce)
            if zone:
                env["SIMCTL_CHILD_TZ"] = zone
            response = ctl("launch", "--terminate-running-process", device, bundle, timeout=245, env=env)
            pid = int(response.split(":")[-1].strip())
            container = Path(ctl("get_app_container", device, bundle, "data", timeout=90))
            report = container / "Documents" / f"zen-dates-{nonce}.json"
            for _ in range(660):
                if report.is_file():
                    break
                time.sleep(0.25)
            data = json.loads(report.read_text())
            if data["pid"] != pid or data["nonce"] != nonce:
                raise ValueError("Stale simulator record")
            (out / (name + ".json")).write_bytes(report.read_bytes())
            summary = {**compare(data), "name": name, "requested": zone, "observed": data["zone"]}
            print(summary, flush=True)
            info["observations"].append(summary)
            (out / "calendar.json").write_text(json.dumps(info, indent=2) + "\n")
        if not diagnostic and any(record["mismatches"]["production"] for record in info["observations"]):
            raise ValueError("An actual schedule did not resolve to the requested instant")
    finally:
        if not os.getenv("GITHUB_ACTIONS"):
            subprocess.run(["xcrun", "simctl", "delete", device], timeout=75, check=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--diagnostic", action="store_true", help="Compare variants before choosing a correction")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zen-calendar-") as temp:
        perform(args.output.resolve(), Path(temp), args.diagnostic)
