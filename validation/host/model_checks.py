"""Interrupt actual Swift tasks after a simulated registration. Never runs in the iOS target."""
import argparse
import csv
import itertools
import json
from pathlib import Path
import subprocess

from run_helpers import Fixture


def run_probe(build, operation, protection, kind, event, existing):
    f = Fixture(build)
    try:
        strict = protection == "strict"
        f.env["ZEN_REVIEW_STRICT"] = str(int(strict))
        if existing:
            result = f.host("arm", 300, "Common", "Old")
            assert result["startReturned"] and result["registered"] == 2
            assert result["strict"] == strict
        if operation == "repair":
            lost = f.host("registered-no-" + kind)
            assert lost["registered"] == 1
        if kind:
            (Path(f.tmp.name) / (kind + "-warning.json")).unlink(missing_ok=True)
            f.env["ZEN_REVIEW_DROP"] = kind
        completed = subprocess.run(
            [f.root / "model-probe", operation, protection, event],
            text=True, env=f.env, capture_output=True, timeout=10,
        )
        context = (operation, protection, kind, event, existing)
        if completed.returncode:
            raise RuntimeError(f"{context} {completed.stderr[:1500]}")
        message = completed.stdout.strip()
        assert message.startswith("verified-"), (message, context)
        f.env.pop("ZEN_REVIEW_DROP", None)
        initial = f.host("inspect")
        original = existing and event != "revoke"
        resumed = operation == "rapid" and strict
        active = original or resumed
        assert initial["storedCount"] == int(active) and initial["pending"] == 0, initial
        assert initial["denyRemoval"] == initial["automaticTime"] == (active and strict)
        if original:
            assert initial["allow"] == ["Common", "Old"] and initial["deadline"] == result["deadline"]
        if event == "revoke":
            ledger = json.loads((Path(f.tmp.name) / "sessions-v1.json").read_text())
            assert "Old" not in json.dumps(ledger)
            if resumed:
                assert initial["allow"] == ["New"] and initial["deadline"] <= result["deadline"]
            elif strict:
                assert initial["interruptedTokens"] == 0 and initial["interruptedUntil"] == result["deadline"]
                again = f.host("resume", 7200, "New")
                assert again["startReturned"] and again["allow"] == ["New"]
                assert again["deadline"] <= result["deadline"]
                active = True
        recovered = f.host("enter")
        assert recovered["registered"] == int(active) * 2 and recovered["storedCount"] == int(active)
        if active:
            f.host("clock", 301, 301, 300)
            f.callback("backup-start")
        clean = f.host("enter")
        assert clean["storedCount"] == clean["registered"] == clean["pending"] == 0, clean
        assert clean["shield"] == "none" and not clean["automaticTime"] and not clean["denyRemoval"]
        return (*context, message, initial["phase"], initial["registered"], clean["phase"])
    finally:
        f.close()


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    rows = [run_probe(args.build, "signals", "ordinary", "", "none", False)]
    for protection in ("ordinary", "strict"):
        rows.append(run_probe(args.build, "rapid", protection, "", "revoke", True))
        for kind, present in itertools.product(("primary", "backup"), (False, True)):
            rows.append(run_probe(args.build, "admit", protection, kind, "cancel", present))
        for kind, event in itertools.product(("primary", "backup"), ("cancel", "revoke")):
            rows.append(run_probe(args.build, "repair", protection, kind, event, True))
    assert len(rows) == 19
    with args.out.open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["operation", "policy", "dropped", "event", "priorRule", "result",
                         "afterInterruption", "remainingRegistrations", "final"])
        writer.writerows(rows)
    print("PASS 19 model controls, including 16 interrupted tasks in independent sandboxes")


if __name__ == "__main__":
    main()
