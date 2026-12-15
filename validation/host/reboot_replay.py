"""Exercise the actual monitor entry point with synthetic clock and store loss.

No devices, wall clocks or OS permissions are changed. Each process has its
own temporary ledger and simulated OS settings. A forced boot is NOT performed.
"""

import argparse
import csv
import itertools
import json
import time
from pathlib import Path

from run_helpers import Fixture

REFERENCE_DATE = 978307200  # Foundation Date encodes seconds after 2001-01-01 UTC.
DURATIONS = (300, 960, 1800, 3600, 5400, 7200)
STORES = ("intact", "missing-guards", "missing-all", "inactive")
UPTIMES = ("lower", "caught-up")
STEPS = ("quarter", "three-quarters", "last-5s", "past-1s",
         "past-15s", "past-30s", "past-45s", "past-60s")


def check_one(build, duration, store, uptime, step, *, hard=False):
    case = Fixture(build)
    case.env["ZEN_REVIEW_STRICT"] = "1"
    if hard:
        case.env["ZEN_REVIEW_HARD"] = "1"
    allowed = [] if hard else ["Maps", "Phone"]
    try:
        initial = case.arm_and_kill(duration, *allowed)
        assert initial["denyRemoval"] and initial["automaticTime"]
        assert initial["backupOffset"] == 45
        directory = Path(case.tmp.name)
        ledger = directory / "sessions-v1.json"
        snapshot = json.loads(ledger.read_text())
        record = snapshot["sessions"][0]
        elapsed = {
            "quarter": duration * 0.25, "three-quarters": duration * 0.75,
            "last-5s": duration - 5, "past-1s": duration + 1,
            "past-15s": duration + 15, "past-30s": duration + 30,
            "past-45s": duration + 45, "past-60s": duration + 60,
        }[step]
        # Move both old observations relative to the new boot, preserving
        # the original session length. The next callback is always injected.
        now = time.time()
        current = time.clock_gettime(time.CLOCK_BOOTTIME)
        delta = min(current / 2, elapsed - 40)
        if delta <= 10:
            raise RuntimeError("Run on a host with more than 20 s of uptime.")
        origin = current + 600 if uptime == "lower" else current - delta
        record.update(startTime=now - elapsed - REFERENCE_DATE,
                      endTime=now - elapsed + duration - REFERENCE_DATE,
                      continuousStart=origin, lastContinuousObservation=origin + 10,
                      anchorRemaining=duration)
        ledger.write_text(json.dumps(snapshot))
        if store.startswith("missing"):
            for name in ("automatic", "remove"):
                (directory / (name + ".json")).unlink()
            if store == "missing-all":
                (directory / "shield.json").unlink()
                if hard:
                    for key in ("domains", "filter"):
                        (directory / (key + ".json")).unlink()
        if store == "inactive":
            (directory / "active.json").write_text("false")
        # The read-only observation must not itself fix a lost rule.
        before = case.host("inspect")
        if store != "intact" or elapsed >= duration:
            assert before["readOnlyPhase"] == "RECOVERING", before
        if store == "missing-all":
            assert before["shield"] == "none" and not before["denyRemoval"] and not before["automaticTime"]
            assert before["domains"] == before["filter"] == "none"
        if store == "inactive":
            assert not before["storeActive"]
        # Include each requested backup time and a 15-second delivery delay.
        action = {"past-1s": "primary-end", "past-15s": "backup-will-start",
                  "past-30s": "backup-will-start", "past-45s": "backup-start",
                  "past-60s": "backup-start"}.get(step, "primary-start")
        assert not case.callback(action)["stderr"]
        after = case.host("inspect")
        if elapsed < duration:
            assert after["readOnlyPhase"] == "LOCKED" and after["storedCount"] == 1, after
            assert after["shield"] == "allExcept" and after["allow"] == allowed
            assert after["domains"] == after["filter"] == ("all" if hard else "none")
            assert after["denyRemoval"] and after["automaticTime"] and after["storeActive"]
            assert after["deadline"] == before["deadline"]
            assert 0 < after["remaining"] <= duration - elapsed + 0.01
            # Advance the two inputs to just beyond the deadline. Leave the
            # session id, strict preference and registered monitor intact.
            case.host("clock", duration + 0.5, duration - 40, duration)
            assert not case.callback("primary-end")["stderr"]
            cleared = case.host("inspect")
        else:
            cleared = after
        assert cleared["storedCount"] == 0 and cleared["readOnlyPhase"] == "UNLOCKED", cleared
        assert not cleared["automaticTime"] and not cleared["denyRemoval"] and cleared["shield"] == "none"
        assert cleared["domains"] == cleared["filter"] == "none"
        return [duration, store, uptime, step, action, before["readOnlyPhase"],
                after["readOnlyPhase"], cleared["readOnlyPhase"]]
    finally:
        case.close()


def main():
    if not __debug__:
        raise SystemExit("Enable assertions when recording test evidence.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--hard", action="store_true", help="Test Hard focus including loss of both web settings")
    args = parser.parse_args()
    cases = itertools.product(DURATIONS, STORES, UPTIMES, STEPS)
    rows = [check_one(args.build, *case, hard=args.hard) for case in cases]
    with args.report.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("durationSeconds", "simulatedStore", "simulatedUptime", "simulatedClock",
                         "injectedCallback", "before", "after", "final"))
        writer.writerows(rows)
    print(f"PASS: {len(rows)} synthetic cases. No actual reboot or OS scheduling measured.")


if __name__ == "__main__":
    main()
