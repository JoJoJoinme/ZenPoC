"""Pairs of isolated real-time controls for clock rollback with and without a Linux reboot."""

import argparse
import tempfile
from pathlib import Path

from guest import Guest, base
from reboot import wait_until


def experiment(seconds, reboot):
    label = f"rollback-{seconds}-{'restart' if reboot else 'same'}-"
    folder = Path(tempfile.mkdtemp(prefix=label, dir=base))
    print(folder, flush=True)
    g = Guest(folder, clock_trial=True)
    run = g.command
    targets = {}
    durations = {"a": 300, "b": 960, "c": 3600}
    done = set()
    g.report["rollbackBySeconds"] = seconds
    g.report["forceRestart"] = reboot

    def observe(key, stage):
        row = run("inspect", key)
        state = row["snapshot"]
        if state["phase"] == "LOCKED":
            assert state["deadline"] == targets[key] + seconds
            assert state["storedCount"] == 1 and state["registered"] == 2
            assert state["shield"] == "allExcept" and state["denyRemoval"] and state["automaticTime"]
        else:
            assert state["phase"] == "UNLOCKED" and state["storedCount"] == 0
            assert state["shield"] == "none" and not state["denyRemoval"] and not state["automaticTime"]
            done.add(key)
        g.step(
            "observed", slot=key, stage=stage, originalClockDeadline=targets[key] + seconds,
            outsideDeadline=targets[key], offset=round(row["outsideTime"] - targets[key], 3),
            phase=state["phase"], remaining=state.get("remaining"),
        )

    try:
        g.boot()
        # Pre-offset the VM before starting. Rebooting will therefore keep
        # the adjusted clock, without changing the host or a physical clock.
        run("plus", seconds=seconds)
        wait_until(g.report["events"][0]["outsideTime"] + 42)
        for key, length in durations.items():
            row = run("arm", key, length)
            assert row["exitSignal"] == 9 and row["snapshot"]["strict"]
            targets[key] = row["snapshot"]["deadline"] - seconds
            assert abs(targets[key] - row["outsideTime"] - length) < 5
        wait_until(targets["a"] - 150)
        for key in durations:
            observe(key, "beforeClockChange")
        rollback = run("minus", seconds=seconds)
        assert abs(rollback["guestTime"] - rollback["outsideTime"]) < 6
        for key in durations:
            observe(key, "afterClockChange")
        assert not done
        hashes = {key: run("witness", key)["sha256"] for key in durations}
        run("sync")
        if reboot:
            g.stop()
            g.boot()
        for key in durations:
            assert hashes[key] == run("witness", key)["sha256"]
        for key in durations:
            observe(key, "beforeFirstCallback")
            run("callback", key)
            observe(key, "afterFirstCallback")
        for key in durations:
            if key in done:
                continue
            wait_until(targets[key] - 8)
            observe(key, "beforeOutsideDeadline")
            # Offsets use elapsed time outside the guest. They do not model
            # how the real DeviceActivity service reacts to a changed clock.
            for event, offset in (("deadline", 3), ("warning", 18), ("backup", 48),
                                  ("manual", 63), ("manual", 96)):
                if key in done:
                    break
                wait_until(targets[key] + offset)
                observe(key, "before-" + str(offset))
                run(event, key)
                observe(key, "after-" + str(offset))
        assert done == set(durations), done
        g.stop(graceful=True)
        g.step("complete", writers=3, oneReboot=reboot)
    except Exception as err:
        g.step("failed", error=str(err)[:640])
        raise
    finally:
        g.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rollback", type=int, choices=(90, 3600), required=True)
    parser.add_argument("--reboot", action="store_true")
    args = parser.parse_args()
    experiment(args.rollback, args.reboot)
