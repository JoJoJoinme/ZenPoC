"""Cross-check complete, real-elapsed host replays. This never checks iOS delivery."""
import argparse
import csv
import itertools
import json
from pathlib import Path


BUILDS = ("debug", "release")
MINUTES = (5, 16, 30, 60, 90, 120)
STRICT = {
    "primary": "primary_end", "reboot_model": "primary_end", "reselect": "primary_end",
    "warning_only": "backup_start_warning", "backup_only": "backup_start",
    "no_wake": "manual_shield", "never_resumed": "interrupted_timer_elapsed",
}
ORDINARY = {
    "cold_return": "at-deadline", "end_injected": "at-deadline", "foreground_only": "at-deadline",
    "backup_injected": "t-plus-61", "no_callback": "user-pressed-shield-after-expiry",
}
FIELDS = ("build", "mode", "minutes", "case", "beforeExpiry", "noWakeObservation",
          "noWakeOffsetSeconds", "finalEvent", "finalPhase", "eventObservationOffsetSeconds")


def verify(path, build, mode, minutes):
    data = json.loads(path.read_text())
    strict = mode == "strict"
    expected = STRICT if strict else ORDINARY
    assert data["durationSeconds"] == minutes * 60, path
    if strict:
        assert data["backupWarningOffsetSeconds"] == 15 and data["backupStartOffsetSeconds"] == 45
    assert {row["case"] for row in data["observations"]} == set(expected), path
    for key, event in expected.items():
        rows = [r for r in data["observations"] if r["case"] == key]
        by_name = {r["step"]: r for r in rows}
        assert len(by_name) == len(rows), (path, key, "duplicate step")
        assert all(a["elapsed"] <= b["elapsed"] for a, b in zip(rows, rows[1:])), (path, key)
        arm = by_name["sigkill" if strict else "host-sigkill"]
        assert rows[0] == arm and arm["registered"] == 2 and arm["phase"] == "LOCKED", (path, key)
        assert arm["shield"] == "allExcept" and arm["allow"] == ["Maps", "Messages"]
        deadline = arm["deadline"]

        def offset(row):
            return row["relativeToOriginalEnd"] if strict else round(row["wall"] - deadline, 3)

        before = by_name["before_end" if strict else "t-minus-10"]
        assert (-6 if strict else -11) <= offset(before) < 0, (path, key, before)
        if key in ("never_resumed", "reselect"):
            lost = by_name["revoked"]
            assert not lost["interruptedTokens"] and lost["interruptedUntil"] == deadline
            assert lost["phase"] == "INTERRUPTED" and lost["shield"] == "none"
        if key == "never_resumed":
            assert before["phase"] == "INTERRUPTED" and before["shield"] == "none"
        else:
            assert before["phase"] == "LOCKED" and before["deadline"] == deadline and before["shield"] == "allExcept"
            if strict:
                assert before["automaticTime"] and before["denyRemoval"]
            if key == "reselect":
                assert before["allow"] == ["Phone"]
            if key == "reboot_model":
                assert by_name["settings_restored_by_injected_start"]["deadline"] == deadline
        no_wake = ""
        no_wake_delta = ""
        if key in ("no_wake", "no_callback"):
            missed = by_name["no_delivery" if strict else "t-plus-61"]
            no_wake, no_wake_delta = missed["phase"], offset(missed)
            assert no_wake_delta >= 60 and no_wake == "LOCKED" and missed["shield"] == "allExcept", (path, missed)
        last = by_name[event]
        assert last["phase"] == ("FAILED_SAFE" if key == "never_resumed" else "UNLOCKED")
        assert last["shield"] == "none" and not last["storedCount"], (path, last)
        assert rows[-1]["shield"] == "none" and not rows[-1]["storedCount"]
        if strict:
            assert not last["automaticTime"] and not last["denyRemoval"]
        minimum = {"backup_start_warning": 15, "backup_start": 45,
                   "t-plus-61": 61, "manual_shield": 60, "user-pressed-shield-after-expiry": 61}
        assert offset(last) >= minimum.get(event, 0) and last["elapsed"] - arm["elapsed"] >= minutes * 60 - 2
        yield (build, mode, minutes, key, before["phase"], no_wake, no_wake_delta, event, last["phase"], offset(last))


def verify_all(folder, durations=MINUTES):
    rows = []
    for build, mode, minutes in itertools.product(BUILDS, ("strict", "timed"), durations):
        path = folder / f"{build}-{mode}-{minutes}.json"
        rows.extend(verify(path, build, mode, minutes))
    assert len(rows) == len(durations) * len(BUILDS) * (len(STRICT) + len(ORDINARY))
    return rows


def main():
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = verify_all(args.folder)
    with args.output.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    print(f"Verified {len(rows)} host cases. No delivery still left a shield at +60s or later in "
          f"{sum(bool(r[5]) for r in rows)} controls.")


if __name__ == "__main__":
    main()
