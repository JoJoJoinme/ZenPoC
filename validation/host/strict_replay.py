"""Elapsed-time experiment on Linux with fake OS stores and deliberately injected callbacks."""

import json
import os
from pathlib import Path
import sys
import time

from run_helpers import Fixture

build, report = Path(sys.argv[1]), Path(sys.argv[2])
duration = int(sys.argv[3])
if duration not in (300, 960, 1800, 3600, 5400, 7200):
    raise SystemExit("Select an internal or release duration in seconds.")
cases = {k: Fixture(build) for k in (
    "primary", "warning_only", "backup_only", "reboot_model", "reselect", "no_wake", "never_resumed"
)}
start = time.monotonic()
rows = []
deadlines = {}


def until(when):
    while when > time.time():
        time.sleep(min(5, max(0, when - time.time())))


def observe(key, step, live, state=None, interrupted=False):
    if state is None:
        state = cases[key].host("inspect")
    meta = {k: state[k] for k in (
        "phase", "registered", "storedCount", "pending", "shield", "allow", "deadline", "denyRemoval",
        "automaticTime", "interruptedUntil", "interruptedTokens", "readOnlyPhase", "storeActive"
    ) if k in state}
    row = {"case": key, "step": step,
           "elapsed": round(time.monotonic() - start, 3),
           "relativeToOriginalEnd": round(time.time() - deadlines[key], 3), **meta}
    rows.append(row)
    report.write_text(json.dumps({
        "environment": "Linux Swift, simulated settings/authorization/registration, injected monitor callbacks. No actual iOS reboot.",
        "durationSeconds": duration, "observations": rows,
    }, indent=2) + "\n")
    assert state["denyRemoval"] == state["automaticTime"] == live, row
    assert state["shield"] == ("allExcept" if live else "none"), row
    assert state["storedCount"] == int(live), row
    if live:
        assert state["storeActive"] and state["deadline"] == deadlines[key], row
        assert state["registered"] == 2
    if interrupted:
        assert state["phase"] == "INTERRUPTED" and state["interruptedTokens"] == 0, row
        assert state["registered"] == 0 and state["interruptedUntil"] == deadlines[key], row
    print(key, step, row["relativeToOriginalEnd"], meta["phase"], flush=True)


try:
    for k, case in cases.items():
        case.env["ZEN_REVIEW_STRICT"] = "1"
        state = case.arm_and_kill(duration, "Maps", "Messages")
        deadlines[k] = state["deadline"]
        observe(k, "sigkill", True)
    deadline = max(deadlines.values())
    assert deadline - min(deadlines.values()) <= 2
    until(deadline - duration + 10)
    for k in ("reselect", "never_resumed"):
        observe(k, "revoked", False, cases[k].host("enter", auth="denied"), interrupted=True)
    # These are deliberate mutations of the local test double, not actions
    # against an iPhone. Model a lower uptime and an unreadable encrypted file.
    reboot = cases["reboot_model"]
    directory = Path(reboot.tmp.name)
    ledger = directory / "sessions-v1.json"
    data = json.loads(ledger.read_text())
    for key in ("continuousStart", "lastContinuousObservation"):
        data["sessions"][0][key] += 1000000
    ledger.write_text(json.dumps(data))
    if os.geteuid() != 0:
        ledger.chmod(0)
        try:
            assert "Failed to reconcile" in reboot.callback("primary-start")["stderr"]
        finally:
            ledger.chmod(0o600)
        observe("reboot_model", "protected_file", True)
    until(deadline - duration + 20)
    for name in ("shield", "automatic", "remove"):
        (directory / (name + ".json")).unlink()
    reboot.callback("primary-start")
    observe("reboot_model", "settings_restored_by_injected_start", True)
    assert any("CLOCK_REANCHOR" in e for e in reboot.host("inspect")["events"])
    resumed = cases["reselect"].host("resume", 7200, "Phone")
    observe("reselect", "resume_after_explicit_selection", True, resumed)
    assert resumed["allow"] == ["Phone"]
    until(deadline - 30)
    cases["warning_only"].callback("primary-will-end")
    observe("warning_only", "early_warning", True)
    until(deadline - 5)
    for k in cases:
        observe(k, "before_end", k != "never_resumed", interrupted=(k == "never_resumed"))
    until(deadline + 0.2)
    for k in ("primary", "reboot_model", "reselect"):
        cases[k].callback("primary-end")
        observe(k, "primary_end", False)
    observe("never_resumed", "interrupted_timer_elapsed", False, cases["never_resumed"].host("enter", auth="denied"))
    assert rows[-1]["phase"] == "FAILED_SAFE"
    until(deadline + 30)
    cases["warning_only"].callback("backup-will-start")
    observe("warning_only", "backup_start_warning", False)
    until(deadline + 60)
    cases["backup_only"].callback("backup-start")
    observe("backup_only", "backup_start", False)
    observe("no_wake", "no_delivery", True)
    cases["no_wake"].callback("shield-button")
    observe("no_wake", "manual_shield", False)
    print("PASS: 7 killed hosts. Callback delivery and reboots simulated, elapsed time real.")
finally:
    for case in cases.values():
        case.close()
