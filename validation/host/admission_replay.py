"""Pause a real Swift start between simulated registrations and commit.
All edits target disposable Linux fixtures after the writer releases its lock.
"""
import argparse
import csv
import itertools
import json
from pathlib import Path

from run_helpers import Fixture


def assert_settings(state, allowed, strict):
    assert state["denyRemoval"] == state["automaticTime"] == strict, state
    if allowed:
        assert state["allow"] == allowed and state["shield"] == "allExcept", state
    else:
        assert "allow" not in state and state["shield"] == "none", state


def advance(row, seconds):
    for key in ("startTime", "endTime", "continuousStart", "lastContinuousObservation"):
        if key in row:
            row[key] -= seconds


def run(build, seconds, pause, previous, incoming, event):
    f = Fixture(build)
    try:
        old = previous != "empty"
        old_strict = previous == "strict"
        new_strict = incoming == "strict"
        old_allowed = ["Common", "OldChoice"] if old else []
        if old:
            f.env["ZEN_REVIEW_STRICT"] = str(int(old_strict))
            prior = f.host("arm", seconds, *old_allowed)
            assert_settings(prior, old_allowed, old_strict)
        f.env["ZEN_REVIEW_STRICT"] = str(int(new_strict))
        f.env["ZEN_REVIEW_PAUSE"] = pause
        ledger = Path(f.tmp.name) / "sessions-v1.json"
        with f.alive("arm", seconds, "Common", "NewChoice") as (writer, signal):
            assert signal.strip() == "REGISTERED", signal
            del f.env["ZEN_REVIEW_PAUSE"]
            waiting = f.host("inspect")
            assert waiting["pending"] == 1 and waiting["storedCount"] == int(old), waiting
            assert_settings(waiting, old_allowed, old_strict)
            snapshot = json.loads(ledger.read_text())
            if event in {"prior-expired", "pending-expired", "abandoned"}:
                scope = "sessions" if event == "prior-expired" else "pending"
                advance(snapshot[scope][0], 65 if event == "abandoned" else seconds + 2)
                ledger.write_text(json.dumps(snapshot))
                if event == "abandoned":
                    f.callback("primary-start")
            elif event == "revoked":
                removed = f.host("enter", auth="denied")
                assert_settings(removed, [], False)
                assert removed["registered"] == 0 and removed["pending"] == 0, removed
                assert "Choice" not in ledger.read_text()
            elif event == "initial-unknown":
                assert_settings(f.host("enter", auth="notDetermined"), old_allowed, old_strict)
            elif event == "callback":
                f.callback("primary-start")
                assert_settings(f.host("inspect"), old_allowed, old_strict)
            else:
                raise ValueError(event)
            output, _ = writer.communicate(input="resume\n", timeout=10)
            assert writer.returncode == 0, output
            response = json.loads(output)
        kept_old = old and event not in ("prior-expired", "revoked")
        committed = event in ("initial-unknown", "callback", "prior-expired")
        assert ("error" not in response) == committed, response
        count = int(kept_old) + int(committed)
        strict = kept_old and old_strict or committed and new_strict
        allowed = ["Common"] if count == 2 else old_allowed if kept_old else ["Common", "NewChoice"] if committed else []
        # No foreground reconciliation is allowed to hide a stale active shield.
        immediate = f.host("inspect")
        assert immediate["storedCount"] == count and not immediate["pending"], immediate
        assert_settings(immediate, allowed, strict)
        if kept_old:
            assert immediate["deadline"] == prior["deadline"]
        if event == "revoked":
            assert "Choice" not in ledger.read_text()
            if old_strict:
                assert immediate["interruptedUntil"] == prior["deadline"]
                assert immediate["interruptedTokens"] == 0
        clean = f.host("enter")
        assert clean["registered"] == count * 2 and clean["storedCount"] == count, clean
        assert_settings(clean, allowed, strict)
        if count:
            for slot in range(count):
                f.host("clock", seconds + 1, seconds + 1, seconds, slot)
            f.callback("backup-start")
            assert_settings(f.host("inspect"), [], False)
        return (seconds, pause, previous, incoming, event, int(committed), count, int(strict))
    finally:
        f.close()


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    total = 0
    with args.out.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("duration", "pausedAt", "old", "new", "event", "admitted", "liveAfter", "strictAfter"))
        for scenario in itertools.product((300, 960, 1800, 3600, 5400, 7200), ("primary", "backup"),
                                          ("empty", "ordinary", "strict"), ("ordinary", "strict"),
                                          ("initial-unknown", "callback", "prior-expired", "pending-expired", "abandoned", "revoked")):
            if scenario[2] == "empty" and scenario[4] == "prior-expired":
                continue
            try:
                writer.writerow(run(args.build, *scenario))
            except Exception:
                print("Failed scenario", scenario, flush=True)
                raise
            total += 1
    print(f"PASS: {total} simulated admission interruptions")


if __name__ == "__main__":
    main()
