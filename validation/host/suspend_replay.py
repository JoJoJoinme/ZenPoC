"""Real 5-minute Linux processes, flock and SIGSTOP. Apple services and wake times are simulated."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import signal
import sys
import time

CASES = list(itertools.product(("debug", "release"), (False, True), ("free", "until10", "until30", "until65")))
DELAY = {"free": 65, "until10": 10, "until30": 30, "until65": 65}
WAKE = [(0, "primary-end"), (15, "backup-will-start"), (45, "backup-start")]
REFERENCE = 978307200  # Swift Date in JSON counts from 2001-01-01 UTC.
SCOPE = "Linux SIGSTOP while idle or paused after a simulated shield write. Not iOS power or scheduling."


def values(folder):
    import fcntl

    def read(key, default=None):
        filename = folder / (key + ".json")
        return json.loads(filename.read_text()) if filename.exists() else default

    with (folder / "zen.lock").open("rb") as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = False
        except BlockingIOError:
            held = True
    state = read("sessions-v1")
    return {"phase": state["phase"], "sessions": len(state["sessions"]), "held": held,
            "shield": read("shield"), "active": read("active", True), "denyRemoval": read("remove"),
            "automaticTime": read("automatic")}


def run(build, name, strict, condition):
    from run_helpers import Fixture

    fixture = Fixture(build)
    try:
        return scenario(fixture, name, strict, condition)
    finally:
        fixture.close()


def scenario(f, name, strict, condition):
    folder = Path(f.tmp.name)
    f.env["ZEN_REVIEW_STRICT"] = str(int(strict))
    if condition != "free":
        f.env["ZEN_REVIEW_AFTER_WRITE"] = "set-shield"
    result = {"build": name, "strict": strict, "condition": condition, "steps": []}
    with f.alive("arm-hold", 300, "Example") as (proc, line):
        f.env.pop("ZEN_REVIEW_AFTER_WRITE", None)
        try:
            if condition != "free":
                assert line.strip() == "WRITE set-shield"
            else:
                assert json.loads(line)["modelPhase"] == "LOCKED"
            proc.send_signal(signal.SIGSTOP)
            pid, status = os.waitpid(proc.pid, os.WUNTRACED)
            assert pid == proc.pid and os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGSTOP
            result["stop"] = os.WSTOPSIG(status)
            ledger = json.loads((folder / "sessions-v1.json").read_text())
            rule, = ledger["sessions"]
            assert rule["strictProtection"] is strict
            end = rule["endTime"] + REFERENCE
            result.update({"start": rule["startTime"] + REFERENCE, "deadline": end})
            anchor = time.monotonic()

            def record(action, **items):
                result["steps"].append({"action": action, "offset": round(time.time() - end, 4),
                                        "elapsed": round(time.monotonic() - anchor, 4),
                                        "state": values(folder), **items})

            record("suspended")
            assert result["steps"][0]["state"]["held"] == (condition != "free")
            timings = [*WAKE, (-2, "before"), (60, "one-minute"), (DELAY[condition], "kill")]
            for delay, action in sorted(timings):
                time.sleep(max(0, end + delay - time.time() + .05))
                if action == "kill":
                    proc.kill()
                    result["exit"] = proc.wait(timeout=5)
                    assert result["exit"] == -signal.SIGKILL
                    record(action)
                elif action in ("before", "one-minute"):
                    record(action)
                else:
                    start = time.time()
                    result_of_callback = f.callback(action)
                    error = result_of_callback["stderr"]
                    assert not error or "Failed to reconcile" in error
                    record(action, requested=delay, invoked=round(start - end, 4), callbackError=error)
            if condition == "until65":
                # Inspect after killing the writer. A read-only host never reconciles.
                stale = f.host("inspect")
                assert stale["readOnlyPhase"] == "RECOVERING" and stale["phase"] == "LOCKED"
                record("read-only")
                response = f.callback("shield-button")
                assert not response["stderr"] and response["stdout"] == "response=close"
                record("manual")
            final = f.host("inspect")
            assert final["readOnlyPhase"] == "UNLOCKED" and final["storedCount"] == 0
            record("verified", events=final["events"])
            return result
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def table(data):
    assert data["scope"] == SCOPE
    items = data["cases"]
    assert [(v["build"], v["strict"], v["condition"]) for v in items] == CASES
    buffer = io.StringIO()
    out = csv.writer(buffer, lineterminator="\n")
    out.writerow(["build", "strict", "condition", "failedCallbacks", "firstClear", "observedAtSeconds",
                  "stillRestrictedAtMinute", "final"])
    for case in items:
        # These records were produced on Linux x86_64. Darwin uses a different SIGSTOP.
        assert case["stop"] == 19 and case["exit"] == -9
        assert 300 <= case["deadline"] - case["start"] < 301
        condition = case["condition"]
        steps = case["steps"]
        lookup = {r["action"]: r for r in steps}
        expected = [op for _, op in sorted([*WAKE, (-2, "before"), (60, "one-minute"), (DELAY[condition], "kill")])]
        manual = condition == "until65"
        assert [s["action"] for s in steps] == ["suspended", *expected, *(["read-only", "manual"] if manual else []),
                                                "verified"]
        assert -301 <= steps[0]["offset"] < -285 and -2 <= lookup["before"]["offset"] < 0
        assert 60 <= lookup["one-minute"]["offset"] < 65
        assert DELAY[condition] <= lookup["kill"]["offset"] < DELAY[condition] + 4
        assert all(a["elapsed"] < b["elapsed"] for a, b in zip(steps, steps[1:]))
        assert max(abs(r["offset"] - steps[0]["offset"] - r["elapsed"]) for r in steps) < 1.0
        failures = 0
        for delay, op in WAKE:
            event = lookup[op]
            assert event["requested"] == delay and delay <= event["invoked"] <= event["offset"] < delay + 9
            blocked = condition != "free" and delay < DELAY[condition]
            assert bool(event["callbackError"]) == blocked
            if blocked:
                assert "Failed to reconcile" in event["callbackError"]
                failures += 1
        first = "manual" if manual else WAKE[failures][1]
        locked = True
        for index, entry in enumerate(steps):
            state = entry["state"]
            if entry["action"] == first:
                locked = False
            assert state["held"] == (condition != "free" and index < steps.index(lookup["kill"]))
            assert state["sessions"] == int(locked)
            assert state["phase"] == ("LOCKED" if locked else "UNLOCKED")
            assert state["active"] == locked
            assert state["shield"] == ({"all": {"except": ["Example"]}} if locked else None)
            assert state["denyRemoval"] == state["automaticTime"] == (True if locked and case["strict"] else None)
        assert (lookup["one-minute"]["state"]["phase"] == "LOCKED") == manual
        out.writerow([case["build"], int(case["strict"]), condition, failures, first,
                      lookup[first]["offset"], int(manual), steps[-1]["state"]["phase"]])
    return buffer.getvalue()


def main():
    if sys.platform != "linux" or int(signal.SIGSTOP) != 19:
        raise SystemExit("Run the live SIGSTOP experiment under Linux x86_64")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("debug", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    builds = {"debug": args.debug, "release": args.release}
    output = args.out
    output.mkdir(parents=True, exist_ok=True)
    proof = {"scope": SCOPE, "binaries": {name: {p: hashlib.sha256((root / p).read_bytes()).hexdigest()
                                                   for p in ("host", "extension")} for name, root in builds.items()}}
    print("Starting 16 independent 5 minute sessions, each stopped during or after a write", flush=True)
    with ThreadPoolExecutor(max_workers=len(CASES)) as pool:
        jobs = [pool.submit(run, builds[k], k, strict, condition) for k, strict, condition in CASES]
        proof["cases"] = [j.result() for j in jobs]
    (output / "suspension.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
    printout = table(proof)
    (output / "suspension.csv").write_text(printout)
    print(printout)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    main()
