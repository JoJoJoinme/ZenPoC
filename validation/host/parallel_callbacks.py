"""Exercise competing writes to the shared ledger in independent Linux processes.

Callbacks are deliberately injected together, including late or out-of-order
ones. This stresses Zen's locking, not the delivery semantics of iOS.
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from run_helpers import Fixture

CALLBACKS = (
    "primary-start", "primary-will-end", "primary-end",
    "backup-will-start", "backup-start", "shield-button",
)
DURATIONS = (300, 960, 1800, 3600, 5400, 7200)


def invoke_together(fixture):
    barrier = Barrier(len(CALLBACKS))

    def trigger(action):
        barrier.wait(timeout=5)
        result = fixture.callback(action)
        assert not result["stderr"], (action, result)
        if action == "shield-button":
            assert result["stdout"] == "response=close", result

    with ThreadPoolExecutor(max_workers=len(CALLBACKS)) as pool:
        list(pool.map(trigger, CALLBACKS))
    return fixture.host("inspect")


def expect_live(state, *, strict, allowed):
    assert state["readOnlyPhase"] == "LOCKED" and state["storedCount"] == 1, state
    assert state["storeActive"] and state["shield"] == "allExcept" and state["allow"] == allowed, state
    assert state["automaticTime"] == state["denyRemoval"] == strict, state


def expect_clear(state, phase):
    assert state["readOnlyPhase"] == phase and not state["storedCount"], state
    assert state["shield"] == "none" and not state["automaticTime"] and not state["denyRemoval"], state
    assert "allow" not in state and state["pending"] == 0, state


def trial(build, seconds):
    fixture = Fixture(build)
    folder = Path(fixture.tmp.name)
    try:
        fixture.env["ZEN_REVIEW_STRICT"] = "1"
        original = fixture.arm_and_kill(seconds, "Maps", "Messages")

        # Model loss of every request before the next monitor callback.
        for name in ("shield", "remove", "automatic"):
            (folder / (name + ".json")).unlink()
        (folder / "active.json").write_text("false")
        current = invoke_together(fixture)
        expect_live(current, strict=True, allowed=["Maps", "Messages"])
        assert current["deadline"] == original["deadline"]

        # Only the ordinary rule survives expiry of the shorter strict one.
        fixture.env.pop("ZEN_REVIEW_STRICT")
        combined = fixture.host("arm", 7200, "Maps", "Phone")
        assert combined["allow"] == ["Maps"] and combined["storedCount"] == 2
        fixture.host("clock", seconds + 1, 5, seconds)
        expect_live(invoke_together(fixture), strict=False, allowed=["Maps", "Phone"])

        # Once all rules have expired, delayed callbacks must not reimpose them.
        fixture.host("clock", 7201, 10, 7200)
        expect_clear(invoke_together(fixture), "UNLOCKED")
        assert fixture.host("enter")["registered"] == 0

        # Simulate already queued callbacks after a confirmed revocation.
        fixture.env["ZEN_REVIEW_STRICT"] = "1"
        original = fixture.arm_and_kill(seconds, "Maps", "Messages")
        names = (folder / "monitors.json").read_bytes()
        fixture.host("enter", auth="denied")
        (folder / "monitors.json").write_bytes(names)
        interrupted = invoke_together(fixture)
        expect_clear(interrupted, "INTERRUPTED")
        assert interrupted["interruptedTokens"] == 0
        assert interrupted["interruptedUntil"] == original["deadline"]
        assert "Maps" not in (folder / "sessions-v1.json").read_text()
    finally:
        fixture.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions when testing the shared ledger.")
    groups = 0
    for _ in range(3):
        for duration in DURATIONS:
            trial(Path(sys.argv[1]), duration)
            groups += 4
    print(f"PASS: {groups} groups of {len(CALLBACKS)} competing simulated callbacks")
