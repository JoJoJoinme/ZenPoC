"""Observe ledger durability over genuine Linux kernel boots, on a private virtual disk."""

import argparse
import tempfile
import time
from pathlib import Path

from guest import Guest, base


def wait_until(epoch):
    while time.time() < epoch:
        time.sleep(max(0, min(15, epoch - time.time())))


def do_trial(long_seconds):
    work = Path(tempfile.mkdtemp(prefix="offline-", dir=base))
    print(work, flush=True)
    g = Guest(work)
    run = g.command
    starts = {}

    def inspect(slot, active=True, still=None, missing=False):
        obs = run("inspect", slot)
        s = obs["snapshot"]
        if active:
            assert (
                s["phase"] == "LOCKED"
                and s["deadline"] == starts[slot]
                and s["registered"] == 2
                and s["strict"]
            ), s
            if still is not None:
                assert (s["remaining"] > 0) == still, s
            if not missing:
                assert (
                    s["allow"] == ["Maps", "Messages"]
                    and s["denyRemoval"]
                    and s["automaticTime"]
                    and s["shield"] == "allExcept"
                ), s
            else:
                assert s["shield"] == "none" and not s["denyRemoval"] and not s["automaticTime"], s
        else:
            assert s["phase"] == "UNLOCKED" and not s["storedCount"] and s["shield"] == "none", s
            assert not s["denyRemoval"] and not s["automaticTime"], s
        return obs

    def boundary(slot, event, delay):
        wait_until(starts[slot] + delay + 2.5)
        overdue = inspect(slot, still=False)
        assert overdue["outsideTime"] >= starts[slot] + delay
        run(event, slot)
        release = inspect(slot, active=False)
        g.step(
            "checkedRelease",
            slot=slot,
            trigger=event,
            requestedOffset=delay,
            observationOffset=round(release["outsideTime"] - starts[slot], 2),
            guestSecondOffset=release["guestTime"] - starts[slot],
        )

    def changed_boot(slot):
        boot = [e for e in g.report["events"] if e["action"] == "boot"]
        assert boot[-2]["guestBoot"] != boot[-1]["guestBoot"]
        last = next(e for e in reversed(g.report["events"]) if e.get("guestBoot") == boot[-2]["guestBoot"])
        assert last["guestAge"] > boot[-1]["guestAge"]
        g.step("clockReset", slot=slot, oldAge=last["guestAge"], newAge=boot[-1]["guestAge"])

    def reanchor(slot, require_reset=True):
        run("callback", slot)
        obs = inspect(slot, still=True)
        if require_reset:
            assert any("CLOCK_REANCHOR" in v and "reboot-fallback" in v for v in obs["snapshot"]["events"]), obs

    try:
        g.boot()
        # Ensure the new uptime will be shorter, even when boot is cold.
        time.sleep(35)
        for slot, seconds in zip("abcdefgh", [300, 300, 300, 300, 960] + [long_seconds] * 3):
            arm = run("arm", slot, seconds)
            state = arm["snapshot"]
            assert state["phase"] == "LOCKED" and state["automaticTime"] and state["denyRemoval"], state
            starts[slot] = state["deadline"]
        witness = {key: run("witness", key)["sha256"] for key in starts}
        run("sync")
        g.stop()
        g.boot()
        changed_boot("a")
        for key in starts:
            assert witness[key] == run("witness", key)["sha256"]
            inspect(key, still=True)
        g.step("allLedgersPersisted", count=len(starts))
        reanchor("a")
        run("drop", "b")
        inspect("b", still=True, missing=True)
        reanchor("b")
        reanchor("e")
        reanchor("f")
        reanchor("g")
        wait_until(starts["a"] - 14)
        for k in "abcd":
            inspect(k, still=True)
        boundary("a", "deadline", 0)
        boundary("b", "warning", 15)
        boundary("c", "backup", 45)
        boundary("d", "manual", 61)
        for k in "efgh":
            inspect(k, still=True)
        wait_until(starts["e"] - 24)
        inspect("e", still=True)
        witness = {k: run("witness", k)["sha256"] for k in "efgh"}
        g.stop(graceful=True)
        wait_until(starts["e"] + 5)
        g.boot()
        changed_boot("e")
        for k in "efgh":
            assert witness[k] == run("witness", k)["sha256"]
        boundary("e", "deadline", 0)
        # A later boot can overtake the recorded uptime of a previous short
        # boot. The checked deadline and protections must still be identical.
        for k in "fgh":
            inspect(k, still=True)
        reanchor("f", False)
        reanchor("g", False)
        wait_until(starts["f"] - 105)
        witness = {k: run("witness", k)["sha256"] for k in "fgh"}
        for k in "fgh":
            inspect(k, still=True)
        g.stop()
        g.boot()
        changed_boot("f")
        for k in "fgh":
            assert witness[k] == run("witness", k)["sha256"]
            inspect(k, still=True)
        run("drop", "g")
        inspect("g", still=True, missing=True)
        # Force the near-expiry boot to be observed at its actual time.
        reanchor("g", False)
        wait_until(starts["f"] - 15)
        for k in "fgh":
            inspect(k, still=True)
        boundary("f", "deadline", 0)
        boundary("g", "backup", 45)
        boundary("h", "manual", 61)
        g.stop(graceful=True)
        g.step("passed", killedWriters=8, realKernelBoots=4, offline=True)
    except Exception as err:
        g.step("failed", error=str(err)[:640])
        raise
    finally:
        g.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=90, choices=(30, 60, 90, 120))
    do_trial(parser.parse_args().minutes * 60)
