"""Exercise every strict/ordinary combination for one to eight concurrent rules.

The policy under test is Swift. The oracle is an independent Python model. All
system settings, applications, clocks on the ledger, and callbacks are fixtures.
"""
import argparse
import csv
from itertools import product
from pathlib import Path
import random

from run_helpers import Fixture


DURATIONS = (300, 960, 1800, 3600, 5400, 7200)
EVENTS = ("primary-end", "backup-will-start", "backup-start", "shield-button", "primary-start")


def verify(state, rules, registered=False):
    assert state["storedCount"] == len(rules) and state["pending"] == 0, state
    strict = any(r[1] for r in rules)
    assert state["denyRemoval"] == state["automaticTime"] == strict, state
    if registered:
        assert state["registered"] == 2 * len(rules), state
    if rules:
        allowed = set.intersection(*(r[2] for r in rules))
        assert state["shield"] == "allExcept" and state["allow"] == sorted(allowed), state
        assert state["phase"] == "LOCKED" and state["storeActive"], state
    else:
        assert state["shield"] == "none" and "allow" not in state, state
        assert state["phase"] == "UNLOCKED", state


def scenario(build, mask):
    fixture = Fixture(build)
    rules = []
    symbols = {"Essential", *(f"Extra{i}" for i in range(len(mask)))}
    number = int("1" + mask, 2)
    rng = random.Random(number)
    expires = []
    try:
        for i, strict in enumerate(mask):
            # Every rule excludes exactly one distinct item. As rules expire,
            # exactly their excluded items should become available again.
            entry = (i, strict == "1", symbols - {f"Extra{i}"}, rng.choice(DURATIONS))
            fixture.env["ZEN_REVIEW_STRICT"] = strict
            state = fixture.host("arm", entry[3], *sorted(entry[2]))
            assert "error" not in state, state
            rules.append(entry)
            verify(state, rules, registered=True)
        failed = fixture.host("arm", 300, "Essential" if len(mask) == 8 else "Disjoint")
        assert "error" in failed, failed
        verify(failed, rules, registered=True)
        # Running out of order matters when the last strict rule expires
        # before an ordinary one. Re-read from another process after each wake.
        while rules:
            slot = rng.randrange(len(rules))
            original, _, _, seconds = rules.pop(slot)
            expires.append(str(original))
            fixture.host("clock", seconds + 2, seconds + 2, seconds, slot)
            reply = fixture.callback(EVENTS[(number + len(rules)) % len(EVENTS)])
            assert not reply["stderr"], reply
            verify(fixture.host("inspect"), rules)
            verify(fixture.host("enter"), rules, registered=True)
        return (len(mask), mask, " ".join(expires), "UNLOCKED")
    finally:
        fixture.close()


def main():
    if not __debug__:
        raise RuntimeError("Python assertions must be enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(("rules", "strictMask", "expirationOrder", "final"))
        for n in range(1, 9):
            for bits in product("01", repeat=n):
                mask = "".join(bits)
                try:
                    writer.writerow(scenario(args.build, mask))
                except Exception:
                    print("Failed combination:", mask, flush=True)
                    raise
            out.flush()
            print(f"PASS: {2 ** n} mode combinations with {n} rules", flush=True)


if __name__ == "__main__":
    main()
