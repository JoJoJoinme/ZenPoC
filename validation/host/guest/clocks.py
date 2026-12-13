import tempfile
import time
from pathlib import Path

from guest import Guest, base


def observe():
    work = Path(tempfile.mkdtemp(prefix="clock-", dir=base))
    print(work, flush=True)
    g = Guest(work, clock_trial=True)
    run = g.command

    def locked(s):
        assert s["phase"] == "LOCKED" and s["allow"] == ["Maps", "Messages"] and s["registered"] == 2
        assert s["automaticTime"] and s["denyRemoval"]

    def clear(s):
        assert (
            s["phase"] == "UNLOCKED"
            and s["shield"] == "none"
            and not s["automaticTime"]
            and not s["denyRemoval"]
        )

    try:
        g.boot()
        # This temporary guest has no Screen Time service. It permits date changes,
        # deliberately exercising the case where iOS does not honor the request.
        a = run("arm", "a", 300)
        locked(a["snapshot"])
        future = run("plus")
        assert future["guestTime"] - a["guestTime"] >= 3600
        first = run("inspect", "a")
        assert first["snapshot"]["remaining"] == 0 and first["snapshot"]["phase"] == "LOCKED"
        run("callback", "a")
        checked = run("inspect", "a")
        clear(checked["snapshot"])
        assert 0 < checked["elapsed"] - a["elapsed"] < 30
        g.step("earlyReleaseAfterForwardClock", elapsedSeconds=round(checked["elapsed"] - a["elapsed"], 3))
        b = run("arm", "b", 300)
        locked(b["snapshot"])
        earlier = run("minus")
        assert b["guestTime"] - earlier["guestTime"] >= 3598
        before = run("inspect", "b")
        locked(before["snapshot"])
        assert 290 < before["snapshot"]["remaining"] <= 301
        run("callback", "b")
        latest = run("inspect", "b")
        locked(latest["snapshot"])
        assert 285 <= latest["snapshot"]["remaining"] <= before["snapshot"]["remaining"]
        g.step("backwardClockBudgetRetained", remaining=latest["snapshot"]["remaining"])
        time.sleep(max(0, b["outsideTime"] + 289 - time.time()))
        pre = run("inspect", "b")
        locked(pre["snapshot"])
        assert 0 < pre["snapshot"]["remaining"] < 24
        time.sleep(max(0, b["outsideTime"] + 303 - time.time()))
        due = run("inspect", "b")
        assert due["snapshot"]["remaining"] == 0 and due["snapshot"]["shield"] == "allExcept"
        run("deadline", "b")
        checked = run("inspect", "b")
        clear(checked["snapshot"])
        assert b["snapshot"]["deadline"] - checked["guestTime"] > 3500
        g.step(
            "backwardClockReleasedOnInjectedEvent", elapsedSeconds=round(checked["elapsed"] - b["elapsed"], 3)
        )
        g.stop(graceful=True)
        g.step("passed")
    finally:
        g.close()


if __name__ == "__main__":
    observe()
