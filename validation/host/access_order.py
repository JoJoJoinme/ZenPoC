"""Test which process sees a policy loss first. This does not simulate Apple token invalidation."""

import argparse
import csv
from itertools import product
from pathlib import Path

from run_helpers import Fixture


MINUTES = (5, 16, 30, 60, 90, 120)
PATHS = ("denial-first", "monitor-first", "shield-first", "no-denial-observed")
HEADERS = ["minutes", "strict", "firstAccess", "oldRequestedBeforeDenial", "denialDelivered",
           "phaseOnReturn", "oldInLedgerOnReturn", "oldRequestedOnReturn", "endChanged"]


def examine(build, minutes, strict, path):
    test = Fixture(build)
    try:
        test.env["ZEN_REVIEW_STRICT"] = str(int(strict))
        original = test.arm_and_kill(minutes * 60, "OldChoice")
        folder = Path(test.tmp.name)
        ledger = folder / "sessions-v1.json"
        assert b"OldChoice" in ledger.read_bytes()
        # Retain the ledger and both registrations, but clear all three fake
        # settings. The reason is unknowable to an extension. This is the
        # same observation a missing store after a reboot would produce.
        for name in ("shield", "remove", "automatic"):
            (folder / (name + ".json")).unlink(missing_ok=True)
        (folder / "active.json").write_text("false")
        absent = test.host("inspect", auth="notDetermined")
        assert absent["registered"] == 2 and absent["phase"] == "LOCKED"
        assert absent["authorizationReadsOnMainActor"] == 0 and absent["readOnlyPhase"] == "RECOVERING"
        assert absent["shield"] == "none" and not absent["storeActive"]
        before = False
        if path in ("monitor-first", "shield-first"):
            receipt = test.callback("primary-start" if path == "monitor-first" else "shield-button")
            assert not receipt["stderr"]
            state = test.host("inspect", auth="notDetermined")
            before = state.get("allow") == ["OldChoice"]
            assert before and state["deadline"] == original["deadline"] and state["storeActive"]
            assert state["denyRemoval"] == state["automaticTime"] == strict
        delivered = path != "no-denial-observed"
        if delivered:
            denial = test.host("enter", auth="denied")
            assert denial["authorizationReadsOnMainActor"] > 0
            assert not denial["registered"] and denial["shield"] == "none"
            assert not denial["denyRemoval"] and not denial["automaticTime"]
            assert b"OldChoice" not in ledger.read_bytes()
            if strict:
                assert denial["interruptedUntil"] == original["deadline"] and denial["interruptedTokens"] == 0
            # Even if another callback runs between denial and reapproval,
            # old choices must stay gone once the denial has been seen.
            assert test.callback("shield-button") == {"stdout": "response=close", "stderr": ""}
        result = test.host("enter", auth="approved")
        stored = b"OldChoice" in ledger.read_bytes()
        applied = result.get("allow") == ["OldChoice"] and result["storeActive"]
        assert stored == applied == (not delivered)
        if delivered:
            assert result["phase"] == ("INTERRUPTED" if strict else "FAILED_SAFE")
            assert result["shield"] == "none" and not result["denyRemoval"] and not result["automaticTime"]
            assert not result["registered"]
        else:
            assert result["phase"] == "LOCKED" and result["registered"] == 2
            assert result["denyRemoval"] == result["automaticTime"] == strict
        final_end = result.get("deadline", result.get("interruptedUntil"))
        assert final_end is None or final_end == original["deadline"]
        return [minutes, int(strict), path, int(before), int(delivered), result["phase"], int(stored), int(applied),
                "" if final_end is None else int(final_end != original["deadline"])]
    finally:
        test.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = [examine(args.build, *values) for values in product(MINUTES, (False, True), PATHS)]
    assert len(rows) == 48
    with args.output.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(HEADERS)
        writer.writerows(rows)
    print("48 policy-loss orderings, including 12 without a denial signal. No real Apple access or tokens.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    main()
