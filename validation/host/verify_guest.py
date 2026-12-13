"""Review the serial observations, including the absence of an automatic release."""

import argparse
import collections
import csv
import io
import json
from pathlib import Path


COLUMNS = [
    "longGroupMinutes",
    "slot",
    "actualMinutes",
    "guestBootCountBeforeRelease",
    "injectedEvent",
    "simulatedSettingsDropped",
    "readBeforeInjection",
    "manualDelayControl",
    "observedAfterInjection",
    "externalOffsetSeconds",
]


def read(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    assert not report["physicalDevice"] and not report["appleScreenTime"]
    events = report["events"]
    assert events[0]["action"] == "boot" and events[-1]["action"] == "passed"
    assert all(a["elapsed"] <= b["elapsed"] for a, b in zip(events, events[1:]))
    assert all(x["net"] == "lo" for x in events if "guestBoot" in x)
    return events, report["binaries"]


def strict(snapshot):
    assert snapshot["phase"] == "LOCKED" and snapshot["storedCount"] == 1
    assert snapshot["denyRemoval"] and snapshot["automaticTime"] and snapshot["allow"] == ["Maps", "Messages"]
    assert snapshot["registered"] == 2 and snapshot["shield"] == "allExcept"


def unlocked(snapshot):
    assert snapshot["phase"] == "UNLOCKED" and snapshot["storedCount"] == 0
    assert not snapshot["denyRemoval"] and not snapshot["automaticTime"] and snapshot["shield"] == "none"


def check_clocks(events):
    first, second = [i for i, e in enumerate(events) if e["action"] == "arm"]
    for idx in (first, second):
        strict(events[idx]["snapshot"])
        assert events[idx]["duration"] == 300 and events[idx]["exitSignal"] == 9
    jump = events[first + 1]
    assert jump["action"] == "plus" and jump["guestTime"] - events[first]["guestTime"] >= 3598
    at = events[first + 2]["snapshot"]
    strict(at)
    assert at["remaining"] == 0 and events[first + 3]["action"] == "callback"
    unlocked(events[first + 4]["snapshot"])
    assert events[first + 4]["elapsed"] - events[first]["elapsed"] < 30
    assert events[second + 1]["action"] == "minus"
    assert events[second]["guestTime"] - events[second + 1]["guestTime"] >= 3598
    observations = [e for e in events[second:] if e["action"] == "inspect"]
    for obs in observations[:-1]:
        strict(obs["snapshot"])
    assert 0 < observations[-3]["snapshot"]["remaining"] < 24
    assert observations[-2]["snapshot"]["remaining"] == 0
    unlocked(observations[-1]["snapshot"])
    assert observations[-1]["elapsed"] - events[second]["elapsed"] >= 300
    assert events[second]["snapshot"]["deadline"] - observations[-1]["guestTime"] > 3500


def verify_reboots(events, minutes):
    boots = [i for i, event in enumerate(events) if event["action"] == "boot"]
    assert len(boots) == len(set(events[i]["guestBoot"] for i in boots)) == 4
    assert events[-1]["killedWriters"] == 8
    assert [e["action"] for e in events if e["action"].endswith("Stop")] == [
        "abruptStop",
        "cleanStop",
        "abruptStop",
        "cleanStop",
    ]
    for i, count in zip(boots[1:], (8, 4, 3)):
        old_age = next(e["guestAge"] for e in reversed(events[:i]) if "guestAge" in e)
        assert old_age > events[i]["guestAge"]
        prior = [e for e in events[:i] if e["action"] == "witness"][-count:]
        after = [e for e in events[i:] if e["action"] == "witness"][:count]
        assert len(prior) == len(after) == count
        assert len({e["slot"] for e in prior}) == count
        for a, b in zip(prior, after):
            assert a["guestBoot"] != b["guestBoot"]
            assert (a["slot"], a["sha256"]) == (b["slot"], b["sha256"])
    triggers = dict(
        zip(
            "abcdefgh",
            ["deadline", "warning", "backup", "manual", "deadline", "deadline", "backup", "manual"],
        )
    )
    for slot, duration in zip("abcdefgh", [5, 5, 5, 5, 16, minutes, minutes, minutes]):
        samples = [e for e in events if e.get("slot") == slot]
        (arm,) = [e for e in samples if e["action"] == "arm"]
        assert arm["exitSignal"] == 9 and arm["duration"] == duration * 60
        strict(arm["snapshot"])
        deadline = arm["snapshot"]["deadline"]
        (done,) = [e for e in samples if e["action"] == "checkedRelease"]
        assert done["trigger"] == triggers[slot]
        eligible = [e for e in samples if e["action"] == "inspect" and e["elapsed"] <= done["elapsed"]]
        assert eligible[0]["guestBoot"] != arm["guestBoot"] and eligible[0]["snapshot"]["remaining"] > 0
        strict(eligible[0]["snapshot"])
        for e in eligible[:-1]:
            assert e["snapshot"]["deadline"] == deadline, (minutes, slot)
        expected_count = 2 if duration == 5 else (3 if duration == 16 else 4)
        before, after = eligible[-2:]
        assert before["guestBoot"] == after["guestBoot"] == events[boots[expected_count - 1]]["guestBoot"]
        assert after["elapsed"] - arm["elapsed"] >= duration * 60 - 2
        strict(before["snapshot"])
        assert before["snapshot"]["remaining"] == 0
        unlocked(after["snapshot"])
        assert abs(after["outsideTime"] - deadline - done["observationOffset"]) < 0.02
        calls = [e["action"] for e in samples if before["elapsed"] < e["elapsed"] < after["elapsed"]]
        assert calls == [done["trigger"]]
        if duration == 16:
            assert events[boots[2] - 1]["outsideTime"] < deadline < events[boots[2]]["outsideTime"]
        else:
            assert eligible[-3]["snapshot"]["remaining"] > 0
        if slot in "dh":
            assert before["outsideTime"] - deadline >= 60
            assert not any(e["action"] == "callback" for e in samples)
        if slot in "bg":
            drops = [i for i, e in enumerate(samples) if e["action"] == "drop"]
            assert len(drops) == 1
            i = drops[0]
            assert samples[i + 1]["snapshot"]["shield"] == "none" and samples[i + 2]["action"] == "callback"
            strict(samples[i + 3]["snapshot"])
        if slot in "abefg":
            assert any("basis=reboot-fallback" in text for e in eligible for text in e["snapshot"]["events"])
        yield (
            minutes,
            slot,
            duration,
            expected_count,
            done["trigger"],
            int(slot in "bg"),
            before["snapshot"]["phase"],
            int(slot in "dh"),
            after["snapshot"]["phase"],
            done["observationOffset"],
        )


def table(directory):
    rows = []
    clocks, binaries = read(directory / "clock.json")
    check_clocks(clocks)
    for minutes in (30, 60, 90, 120):
        events, tools = read(directory / f"reboot-{minutes}.json")
        assert tools == binaries
        rows.extend(verify_reboots(events, minutes))
    assert len(rows) == 32 and sum(r[7] for r in rows) == 8
    assert collections.Counter(r[4] for r in rows) == {"deadline": 12, "warning": 4, "backup": 8, "manual": 8}
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    return stream.getvalue()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    args.summary.write_text(table(args.directory))
    print("32 guest replays and 2 clock observations verified. These are not iOS restrictions.")
