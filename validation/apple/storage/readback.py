"""Negative control on an empty simulator. No shields, user data, personal device or real session."""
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
    result = {"scope": "No authorization, no tokens, no shields, no session; effective policy not measured",
              "api": "ManagedSettingsStore", "hardware": False, "events": [], "sdk": sdk_details("iphonesimulator", 27)}
    nonce = str(uuid4())

    def note(stage, **data):
        row = dict(stage=stage, time=time.time(), **data)
        print(row, flush=True)
        result["events"].append(row)
        (out / "settings.json").write_text(json.dumps(result, indent=2) + "\n")

    def empty(observation):
        return all(observation[k] == "unset" for k in ("denyAppRemoval", "requireAutomaticDateAndTime"))

    note("building")
    app, bundle, _ = build(scratch, 45, source="ReadbackProbe.swift")
    _, runtime = destination()
    # All deployment commands, including uninstall, target this freshly created UDID only.
    device = ctl("create", "ZenReadback-" + nonce[:8], MODEL, runtime)
    if len(device) != 36:
        raise RuntimeError("Expected a single new simulator identifier")

    def observe(stage, documents):
        env = dict(os.environ, SIMCTL_CHILD_ZEN_FIXTURE_ID=nonce, SIMCTL_CHILD_ZEN_FIXTURE_STEP=stage)
        response = ctl("launch", "--terminate-running-process", device, bundle, timeout=225, env=env)
        pid = int(response.split(":")[-1].strip())
        path = documents / f"zen-fresh-{nonce}-{stage}.json"
        record = None
        for _ in range(300):
            if path.exists():
                record = json.loads(path.read_text())
                if record.get("stage") == "finished":
                    break
            time.sleep(0.25)
        if record:
            (out / (stage + ".json")).write_text(json.dumps(record, indent=2) + "\n")
        if (not record or record["stage"] != "finished" or (record["pid"], record["id"], record["step"]) != (pid, nonce, stage)
                or record["initialStatus"] != "Not Determined" or record["finalStatus"] != "Not Determined"):
            raise RuntimeError("Incomplete control or unexpected consent state")
        note(stage, os=record["os"], markerMatches=record["markerMatches"], before=record["before"])
        if not empty(record["before"]):
            raise RuntimeError("Non-empty settings before operation. Stop without uninstall.")
        return record

    def install():
        ctl("install", device, str(app), timeout=310)
        return Path(ctl("get_app_container", device, bundle, "data", timeout=235)) / "Documents"

    try:
        note("newSimulator", runtime=runtime, model=MODEL)
        ctl("bootstatus", device, "-b", timeout=265)
        documents = install()
        sample = observe("measure", documents)
        if not empty(sample["cleared"]) or sample["markerAtLaunch"]:
            raise RuntimeError("Unconfirmed cleanup. Stop without uninstall.")
        note("cleared", readback=sample["anotherInstance"], final=sample["cleared"])
        ctl("terminate", device, bundle, timeout=70)
        prior = observe("restart", documents)
        if not prior["markerMatches"]:
            raise RuntimeError("Marker missing before uninstall")
        ctl("terminate", device, bundle, timeout=65)
        ctl("uninstall", device, bundle, timeout=190)
        note("uninstalledAfterClear")
        fresh = install()
        again = observe("reinstall", fresh)
        note("controlCompleted", markerSurvived=again["markerMatches"], containerChanged=fresh != documents)
    except Exception as exc:
        note("failed", reason=str(exc))
        raise
    finally:
        if not os.getenv("GITHUB_ACTIONS"):
            ctl("delete", device, timeout=90)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    with tempfile.TemporaryDirectory() as directory:
        perform(parser.parse_args().out, Path(directory))
