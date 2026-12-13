"""Start in old Linux builds and recover in the new one, sharing the same test sandbox.

All Apple APIs are test doubles. This exercises real on-disk format compatibility,
not App Store installation, iOS migration, or retention of actual OS restrictions.
"""
import argparse
import csv
import itertools
import json
from pathlib import Path

from run_helpers import Fixture

DURATIONS = (300, 960, 1800, 3600, 5400, 7200)
LEGACY = ("96e02ef", "8b69a9a")
STRICT_SOURCE = "f5621fb"
CASES = ("relaunch", "unknown", "monitor", "repair", "denied", "past-deadline")


def run(old, new, source, seconds, strict, stage):
    test = Fixture(old)
    try:
        if strict:
            test.env["ZEN_REVIEW_STRICT"] = "1"
        initial = test.arm_and_kill(seconds, "Maps", "Messages")
        assert bool(initial.get("denyRemoval")) == strict, initial
        records = Path(test.tmp.name)
        ledger = records / "sessions-v1.json"
        if stage.startswith("interrupted"):
            assert test.host("enter", auth="denied")["phase"] == "INTERRUPTED"
        elif stage == "past-deadline":
            test.host("clock", seconds + 1, seconds + 1, seconds)
        elif stage == "repair":
            # Remove only the simulated registration of the backup in the
            # old environment. Keep the old, serialized session untouched.
            p = records / "monitors.json"
            entries = json.loads(p.read_text())
            keep = [n for n in entries if "recovery." not in n["rawValue"]]
            assert len(keep) == 1, entries
            p.write_text(json.dumps(keep))
        before = ledger.read_bytes()
        test.root = new.resolve()
        first = test.host("inspect")
        assert ledger.read_bytes() == before, "A read-only observation mutated a migrated record"
        if stage.startswith("interrupted"):
            assert first["phase"] == "INTERRUPTED" and first["interruptedTokens"] == 0
            assert first["interruptedUntil"] == initial["deadline"]
            if stage == "interrupted-resume":
                live = test.host("resume", 7200, "NewChoice")
                assert live["allow"] == ["NewChoice"] and live["deadline"] == initial["deadline"]
                assert live["denyRemoval"] and live["automaticTime"]
                test.host("clock", seconds + 1, seconds + 1, seconds)
                test.callback("primary-end")
            else:
                test.host("clock", seconds + 1, seconds + 1, seconds, -1)
                assert test.host("enter", auth="denied")["phase"] == "FAILED_SAFE"
        elif stage == "past-deadline":
            assert first["readOnlyPhase"] == "RECOVERING", first
            test.callback("backup-start")
        elif stage == "denied":
            interrupted = test.host("enter", auth="denied")
            assert interrupted["registered"] == 0
            assert (interrupted["phase"] == "INTERRUPTED") == strict
            assert "Messages" not in ledger.read_text() and "Maps" not in ledger.read_text()
            if strict:
                assert interrupted["interruptedUntil"] == initial["deadline"]
        else:
            if stage == "monitor":
                test.callback("primary-start")
            elif stage == "unknown":
                test.host("enter", auth="notDetermined")
            else:
                test.host("enter")
            live = test.host("inspect")
            assert live["readOnlyPhase"] == "LOCKED" and live["registered"] == 2, live
            assert live["deadline"] == initial["deadline"], live
            assert live["allow"] == ["Maps", "Messages"], live
            assert live["strict"] == live["denyRemoval"] == live["automaticTime"] == strict, live
            test.host("clock", seconds + 1, seconds + 1, seconds)
            test.callback("primary-end")
        final = test.host("inspect")
        assert final["storedCount"] == 0 and final["pending"] == 0, final
        assert final["shield"] == "none" and not final["automaticTime"] and not final["denyRemoval"], final
        if stage not in ("denied", "interrupted-expire"):
            assert final["readOnlyPhase"] == "UNLOCKED", final
        return (source, seconds, int(strict), stage, first["readOnlyPhase"], final["readOnlyPhase"])
    finally:
        test.close()


def main():
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path, help="Directory with old host builds under their short commit IDs")
    parser.add_argument("current", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    rows = []
    profiles = [(source, False) for source in LEGACY] + [(STRICT_SOURCE, False), (STRICT_SOURCE, True)]
    for (source, strict), seconds in itertools.product(profiles, DURATIONS):
        cases = CASES + (("interrupted-resume", "interrupted-expire") if strict else ())
        for stage in cases:
            rows.append(run(args.previous / source, args.current, source, seconds, strict, stage))
    with args.out.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("fromCommit", "seconds", "strict", "case", "firstObservation", "lastObservation"))
        writer.writerows(rows)
    print(f"PASS: {len(rows)} upgrades across Linux builds, using simulated Apple services.")


if __name__ == "__main__":
    main()
