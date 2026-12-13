"""Exercise the end of the backup interval after intentionally omitting all first-minute events."""
import argparse
import csv
import hashlib
import io
import itertools
import json
from pathlib import Path
import time
from concurrent.futures import ThreadPoolExecutor, as_completed


DURATIONS = (5, 16, 90)
OFFSETS = {"backup-will-end": 975, "backup-end": 1005, "manual": 1010}
SCOPE = "Linux real time, killed host, simulated services and explicit events. No observed iOS wake."
CASES = list(itertools.product(("debug", "release"), (False, True), DURATIONS, OFFSETS))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(build, name, strict, minutes, trigger):
    from run_helpers import Fixture

    f = Fixture(build)
    try:
        f.env["ZEN_REVIEW_STRICT"] = str(int(strict))
        started = time.monotonic()
        armed = f.arm_and_kill(minutes * 60, "Example")
        assert armed["strict"] == strict and armed["backupOffset"] == 45
        folder = Path(f.tmp.name)
        assert json.loads((folder / "backup-warning.json").read_text()) == 30
        ledger = folder / "sessions-v1.json"
        frozen = sha(ledger)
        end = armed["deadline"]
        result = {"build": name, "strict": strict, "duration": minutes, "trigger": trigger, "deadline": end,
                  "backupStart": armed["backupOffset"], "backupWarning": 30, "initialSHA256": frozen, "steps": []}

        def wait(offset):
            time.sleep(max(0, end + offset - time.time() + .10))

        def observe(step):
            state = f.host("inspect")
            record = {k: state[k] for k in ("phase", "readOnlyPhase", "storedCount", "shield", "storeActive",
                                             "denyRemoval", "automaticTime", "expirySummary", "registered")}
            record.update(step=step, relative=round(time.time() - end, 3),
                          elapsed=round(time.monotonic() - started, 3), ledgerSHA256=sha(ledger))
            result["steps"].append(record)
            return state

        observe("afterKill")
        wait(-6)
        observe("before")
        wait(60)
        observe("oneMinute")
        wait(970)
        observe("beforeLateWarning")
        if trigger != "backup-will-end":
            wait(1000)
            observe("beforeLateEnd")
        if trigger == "manual":
            wait(1006)
            observe("stillNoCallback")
        wait(OFFSETS[trigger])
        result["invoked"] = round(time.time() - end, 3)
        receipt = f.callback("shield-button" if trigger == "manual" else trigger)
        assert not receipt["stderr"]
        if trigger == "manual":
            assert receipt["stdout"] == "response=close"
        result["events"] = observe("after")["events"]
        return result
    finally:
        f.close()


def table(data):
    assert data["scope"] == SCOPE and data["complete"]
    records = data["observations"]
    assert [(r["build"], r["strict"], r["duration"], r["trigger"]) for r in records] == CASES
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["build", "strict", "minutes", "trigger", "stillLockedAtSeconds", "invokedAtSeconds",
                     "observedReleaseAtSeconds", "finalPhase"])
    for row in records:
        assert row["backupStart"] == 45 and row["backupWarning"] == 30
        trigger = row["trigger"]
        points = row["steps"]
        targets = {"before": -6, "oneMinute": 60, "beforeLateWarning": 970}
        if trigger != "backup-will-end":
            targets["beforeLateEnd"] = 1000
        if trigger == "manual":
            targets["stillNoCallback"] = 1006
        assert [p["step"] for p in points] == ["afterKill", *targets, "after"]
        assert all(a["elapsed"] < b["elapsed"] for a, b in zip(points, points[1:]))
        assert abs(points[0]["relative"] + 60 * row["duration"]) < 3
        for point in points[:-1]:
            early = point["step"] in ("afterKill", "before")
            assert point["readOnlyPhase"] == ("LOCKED" if early else "RECOVERING")
            assert point["phase"] == "LOCKED" and point["storedCount"] == 1 and point["registered"] == 2
            assert point["shield"] == "allExcept" and point["storeActive"]
            assert point["denyRemoval"] == point["automaticTime"] == row["strict"]
            assert point["ledgerSHA256"] == row["initialSHA256"]
            if point["step"] in targets:
                offset = targets[point["step"]]
                assert offset <= point["relative"] < offset + 4
        end = points[-1]
        assert points[-2]["relative"] < row["invoked"] <= end["relative"]
        assert OFFSETS[trigger] <= row["invoked"] and end["elapsed"] >= 60 * row["duration"] + OFFSETS[trigger] - 1
        assert end["phase"] == end["readOnlyPhase"] == "UNLOCKED" and end["storedCount"] == 0
        assert end["shield"] == "none" and not end["storeActive"] and not end["denyRemoval"] and not end["automaticTime"]
        message = {"backup-will-end": "monitor.willEnd.zen.session.recovery.", "backup-end": "monitor.end.zen.session.recovery.",
                   "manual": "shield.checkDeadline"}[trigger]
        assert any("RECOVERING " + message in s for s in row["events"])
        assert any("EXPIRED clock=" in s for s in row["events"])
        assert ("点屏蔽页按钮后核对" in end["expirySummary"]) == (trigger == "manual")
        writer.writerow([row["build"], int(row["strict"]), row["duration"], trigger,
                         points[-2]["relative"], row["invoked"], end["relative"], end["phase"]])
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("debug", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    folders = {"debug": args.debug.resolve(), "release": args.release.resolve()}
    args.out.mkdir(parents=True, exist_ok=False)
    overall = {"scope": SCOPE, "complete": False, "binaries": {
        n: {f: sha(p / f) for f in ("host", "extension")} for n, p in folders.items()}}
    complete = {}
    errors = []
    with ThreadPoolExecutor(max_workers=len(CASES)) as pool:
        jobs = {}
        for key in sorted(CASES, key=lambda k: -k[2]):
            jobs[pool.submit(run, folders[key[0]], *key)] = key
            time.sleep(.15)
        print("Launched", len(jobs), "isolated sessions", flush=True)
        for job in as_completed(jobs):
            key = jobs[job]
            try:
                complete[key] = job.result()
                print(key, complete[key]["steps"][-1]["relative"], flush=True)
            except Exception as exc:
                errors.append((key, str(exc)))
                print("failed", key, repr(exc), flush=True)
            overall["observations"] = [complete[k] for k in CASES if k in complete]
            (args.out / "late.json").write_text(json.dumps(overall, ensure_ascii=False, indent=2) + "\n")
    if errors:
        raise RuntimeError(errors)
    overall["complete"] = True
    csv_text = table(overall)
    (args.out / "late.json").write_text(json.dumps(overall, ensure_ascii=False, indent=2) + "\n")
    (args.out / "late.csv").write_text(csv_text)
    print("Verified all 36 late recovery controls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    main()
