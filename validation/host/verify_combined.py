"""Reconstruct the outcome using the outside clock and raw VM reads, not the adjusted wall time."""
import argparse
import csv
import io
import json
from pathlib import Path

from verify_guest import strict, unlocked


def inspect(data, seconds, restart, binaries):
    assert data["rollbackBySeconds"] == seconds and data["forceRestart"] == restart
    assert not data["physicalDevice"] and not data["appleScreenTime"] and data["binaries"] == binaries
    events = data["events"]
    assert events[-1]["action"] == "complete" and events[-1]["writers"] == 3
    assert all(a["elapsed"] <= b["elapsed"] for a, b in zip(events, events[1:]))
    assert all(e["net"] == "lo" for e in events if "guestBoot" in e)
    boots = [e for e in events if e["action"] == "boot"]
    assert len(boots) == len({e["guestBoot"] for e in boots}) == 1 + int(restart)
    assert sum(e["action"] == "abruptStop" for e in events) == int(restart)
    assert events[-2]["action"] == "cleanStop"
    (shift,) = [e for e in events if e["action"] == "minus"]
    assert abs(shift["guestTime"] - shift["outsideTime"]) < 6
    assert events[1]["action"] == "plus"
    assert abs(events[1]["guestTime"] - events[1]["outsideTime"] - seconds) < 6
    for key, duration in (("a", 300), ("b", 960), ("c", 3600)):
        records = [e for e in events if e.get("slot") == key]
        (arm,) = [e for e in records if e["action"] == "arm"]
        assert arm["duration"] == duration and arm["exitSignal"] == 9
        strict(arm["snapshot"])
        initial = arm["snapshot"]["deadline"]
        deadline = initial - seconds
        assert abs(arm["guestTime"] - arm["outsideTime"] - seconds) < 6
        assert abs(deadline - arm["outsideTime"] - duration) < 5
        hashes = [e for e in records if e["action"] == "witness"]
        assert len(hashes) == 2 and hashes[0]["sha256"] == hashes[1]["sha256"]
        assert (hashes[0]["guestBoot"] != hashes[1]["guestBoot"]) == restart
        assert (hashes[0]["guestAge"] > hashes[1]["guestAge"]) == restart
        stages = []
        pairs = {}
        for i, entry in enumerate(records):
            if entry["action"] != "observed":
                continue
            actual = records[i - 1]
            assert actual["action"] == "inspect"
            state = actual["snapshot"]
            assert state["phase"] == entry["phase"] and state.get("remaining") == entry["remaining"]
            assert entry["outsideDeadline"] == deadline and entry["originalClockDeadline"] == initial
            assert abs(actual["outsideTime"] - deadline - entry["offset"]) < .003
            assert abs(actual["elapsed"] - arm["elapsed"] - (actual["outsideTime"] - arm["outsideTime"])) < .5
            if entry["stage"] == "beforeClockChange":
                assert actual["elapsed"] < shift["elapsed"]
                assert abs(actual["guestTime"] - actual["outsideTime"] - seconds) < 6
            else:
                assert actual["elapsed"] > shift["elapsed"] and abs(actual["guestTime"] - actual["outsideTime"]) < 6
            if entry["phase"] == "LOCKED":
                strict(state)
                assert state["deadline"] == initial
            else:
                unlocked(state)
            stages.append(entry["stage"])
            pairs[entry["stage"]] = (actual, entry)
        phases = [pairs[s][1]["phase"] for s in stages]
        assert phases == (len(phases) - 1) * ["LOCKED"] + ["UNLOCKED"]
        assert len(stages) == len(pairs)
        expected = ["beforeClockChange", "afterClockChange", "beforeFirstCallback", "afterFirstCallback"]
        after = pairs["afterClockChange"][1]
        before = pairs["beforeFirstCallback"][1]
        assert abs(after["remaining"] + after["offset"]) < 6
        first = pairs["afterFirstCallback"][0]["snapshot"]
        assert any("basis=reboot-fallback" in text for text in first["events"]) == restart
        actions = [e["action"] for e in records if e["action"] in ("callback", "deadline", "warning", "backup", "manual")]
        last = pairs[stages[-1]][1]
        manual = ""
        if restart and seconds == 3600:
            assert before["remaining"] == 0 and last["offset"] < -60 and actions == ["callback"]
            result = "early-on-recovery"
        else:
            expected.append("beforeOutsideDeadline")
            offsets = (3, 18, 48, 63, 96) if restart else (3,)
            for offset in offsets:
                expected.extend([f"before-{offset}", f"after-{offset}"])
                assert pairs[f"before-{offset}"][1]["offset"] >= offset
            if restart:
                assert abs(before["remaining"] + before["offset"] - seconds) < 6
                assert actions == ["callback", "deadline", "warning", "backup", "manual", "manual"]
                manual = pairs["after-63"][1]["phase"]
                assert manual == "LOCKED" and last["offset"] >= 96
                result = "late-manual"
            else:
                assert abs(before["remaining"] + before["offset"]) < 6
                assert actions == ["callback", "deadline"] and 3 <= last["offset"] < 60
                result = "on-injected-end"
        assert stages == expected
        yield (seconds, int(restart), duration // 60, round(after["remaining"], 3),
               round(before["remaining"], 3), first["phase"], manual, actions[-1], last["offset"], result)


def table(directory, binaries):
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["rollbackSeconds", "reboot", "durationMinutes", "afterRollbackRemainingSeconds",
                     "beforeFirstEventRemainingSeconds", "afterFirstEventPhase", "after63sManualPhase",
                     "releaseEvent", "releaseOffsetOnOutsideClock", "outcome"])
    for seconds in (90, 3600):
        for restart in (False, True):
            name = f"rollback-{seconds}-{'restart' if restart else 'same'}.json"
            records = list(inspect(json.loads((directory / name).read_text()), seconds, restart, binaries))
            assert len(records) == 3
            writer.writerows(records)
    return stream.getvalue()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use Python with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    binaries = json.loads((args.folder / "clock.json").read_text())["binaries"]
    args.csv.write_text(table(args.folder, binaries))
    print("Verified 12 clock rollback cases. No iOS clocks were changed.")
