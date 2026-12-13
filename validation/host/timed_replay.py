"""Wall-clock comparison with 5 killed hosts and separately invoked extension processes."""

import json
import sys
import time
from pathlib import Path

from run_helpers import Fixture

build, report = Path(sys.argv[1]), Path(sys.argv[2])
duration = int(sys.argv[3]) if len(sys.argv) == 4 else 300
if duration not in (300, 960, 1800, 3600, 5400, 7200):
    raise SystemExit("Select a supported internal or release duration in seconds.")
cases = {
    k: Fixture(build) for k in ["cold_return", "end_injected", "no_callback", "backup_injected", "foreground_only"]
}
observations = []
start = time.monotonic()


def note(k, action, record):
    now = time.time()
    info = {
        x: record[x]
        for x in [
            "phase",
            "storedCount",
            "registered",
            "shield",
            "allow",
            "remaining",
            "deadline",
            "readOnlyPhase",
            "modelPhase",
        ]
        if x in record
    }
    if "remaining" in info:
        info["remaining"] = round(info["remaining"], 3)
    observations.append(
        {
            "case": k,
            "step": action,
            "elapsed": round(time.monotonic() - start, 3),
            "wall": round(now, 3),
            **info,
        }
    )
    print(k, action, info, flush=True)
    report.write_text(
        json.dumps(
            {
                "environment": "Swift Linux, simulated authorization / store / monitor registration, injected callbacks, no iOS runtime",
                "durationSeconds": duration,
                "observations": observations,
            },
            indent=2,
        )
        + "\n"
    )


def until(when):
    while when > time.time():
        time.sleep(min(10, max(0, when - time.time())))


try:
    deadline = 0
    for k, case in cases.items():
        armed = case.arm_and_kill(duration, "Maps", "Messages")
        note(k, "host-sigkill", armed)
        deadline = max(deadline, armed["deadline"])
    for k, case in cases.items():
        after = case.host("inspect")
        note(k, "after-kill", after)
        assert after["shield"] == "allExcept"
    cold = cases["cold_return"]
    enter = cold.host("enter", auth="notDetermined")
    note("cold_return", "enter-notDetermined", enter)
    assert enter["registered"] == 2 and enter["storedCount"] == 1
    until(deadline - 10)
    for k, case in cases.items():
        observed = case.host("inspect")
        note(k, "t-minus-10", observed)
        assert observed["shield"] == "allExcept" and observed["remaining"] > 0
    until(deadline + 0.4)
    for k, case in cases.items():
        if k in ("end_injected", "cold_return"):
            case.callback("primary-end")
        if k == "foreground_only":
            case.host("enter", auth="notDetermined")
        observed = case.host("inspect")
        note(k, "at-deadline", observed)
        assert (observed["shield"] == "none") == (k in ("cold_return", "end_injected", "foreground_only"))
    until(deadline + 61)
    cases["backup_injected"].callback("backup-start")
    for k, case in cases.items():
        observed = case.host("inspect")
        note(k, "t-plus-61", observed)
        assert (observed["shield"] == "none") == (k != "no_callback")
    response = cases["no_callback"].callback("shield-button")
    assert response["stdout"] == "response=close"
    note("no_callback", "user-pressed-shield-after-expiry", cases["no_callback"].host("inspect"))
    assert cases["no_callback"].host("inspect")["shield"] == "none"
    print("PASS: 5 killed hosts with controlled callback delivery")
finally:
    for case in cases.values():
        case.close()
