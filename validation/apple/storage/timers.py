"""Negative control for Apple's empty DeviceActivity timer, on a new simulator only."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time
from uuid import uuid4
from verify import build, ctl, destination, MODEL, sdk_details


def perform(out, scratch):
    out.mkdir(parents=True, exist_ok=True)
    report = {"scope": "No consent request, no tokens, no usage thresholds, no settings, no Zen session",
              "hardware": False, "api": "DeviceActivityCenter.startMonitoring", "events": [],
              "sdk": sdk_details("iphonesimulator", 27)}
    nonce = str(uuid4()).upper()

    def note(stage, **details):
        item = dict(stage=stage, time=time.time(), **details)
        report["events"].append(item)
        print(item, flush=True)
        (out / "timers.json").write_text(json.dumps(report, indent=2) + "\n")

    note("buildingDisposableTimer")
    app, bundle, _ = build(scratch, 44, source="TimerProbe.swift", monitor="TimerMonitor.swift")
    _, runtime = destination()
    device = ctl("create", "ZenTimers-" + nonce[:8], MODEL, runtime)

    def read(step):
        env = dict(os.environ, SIMCTL_CHILD_ZEN_TIMER_ID=nonce, SIMCTL_CHILD_ZEN_TIMER_ACTION=step)
        response = ctl("launch", "--terminate-running-process", device, bundle, timeout=200, env=env)
        pid = int(response.split(":")[-1].strip())
        saved = path / "Documents" / f"zen-timer-{step}-{nonce}.json"
        row = None
        for _ in range(290):
            if saved.is_file():
                row = json.loads(saved.read_text())
                if row["stage"] == "observed":
                    break
            time.sleep(0.25)
        if row:
            (out / (step + ".json")).write_text(json.dumps(row, indent=2) + "\n")
        if (not row or row["stage"] != "observed" or (row["id"], row["step"], row["pid"]) != (nonce, step, pid)
                or row["authorizationBefore"] != "Not Determined" or row["authorizationAfter"] != "Not Determined"):
            raise RuntimeError(f"Could not establish an unchanged unapproved simulator state for {step}.")
        note(step, os=row["os"], pid=pid, visibleCount=len(row["final"]), eventsObserved=len(row["events"]))
        return row

    try:
        note("freshSimulator", runtime=runtime, model=MODEL)
        ctl("bootstatus", device, "-b", timeout=260)
        ctl("install", device, str(app), timeout=300)
        # Let CoreSimulator finish its cold installation before starting
        # the timer. Resolve once, with the full cold-launch budget, so an
        # IPC delay looking up the container cannot eat the five-minute test.
        path = Path(ctl("get_app_container", device, bundle, "data", timeout=245))
        note("resolvedContainer")
        first = read("register")
        attempts = first["attempts"]
        expected = ["clock." + nonce + "." + name for name in ("primary", "recovery")]
        if (first["initial"] or len(attempts) != 2 or [x["name"] for x in attempts] != expected or
                not all(x["datesMatch"] and not x["eventCount"] for x in attempts) or
                not 300 <= first["deadline"] - first["started"] < 301 or
                [row["start"] for row in attempts] != [first["deadline"] - 960, first["deadline"] + 45]):
            raise ValueError("Invalid empty-monitor fixture")
        returned = sum(x["returned"] for x in attempts)
        note("startMonitoring", normalReturns=returned, thrownErrors=[x["error"] for x in attempts if not x["returned"]])
        # If any timer was accepted, wait long enough to observe it, without
        # simulating a single callback. The VM has no data or active policies.
        if returned or first["final"]:
            ctl("terminate", device, bundle)
            note("waitingForSystem", until=first["deadline"] + 65)
            while time.time() < first["deadline"] + 65:
                time.sleep(max(0, min(5, first["deadline"] + 65 - time.time())))
            read("inspect")
        if read("stop")["final"]:
            raise ValueError("The disposable timer is still registered")
        note("controlCompleted", successOfExperimentDoesNotImplyAuthorization=True)
    except Exception as exc:
        note("failed", reason=str(exc))
        raise
    finally:
        if not os.getenv("GITHUB_ACTIONS"):
            ctl("delete", device, timeout=90)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    with tempfile.TemporaryDirectory() as folder:
        perform(parser.parse_args().out, Path(folder))
