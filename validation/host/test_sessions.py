"""Regression tests against the production Swift model, engine and extensions on Linux."""
import json
import os
import subprocess
import unittest
from pathlib import Path

from run_helpers import Fixture


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.f = Fixture(os.environ["ZEN_BUILD"])
        self.addCleanup(self.f.close)
        self.data = Path(self.f.tmp.name)

    def active(self, result, count=1, registered=2):
        self.assertEqual(result["storedCount"], count, result)
        self.assertEqual(result["pending"], 0, result)
        self.assertEqual(result["shield"], "allExcept", result)
        self.assertEqual(result["registered"], registered, result)

    def released(self, result):
        self.assertEqual(result["storedCount"], 0, result)
        self.assertEqual(result["pending"], 0, result)
        self.assertEqual(result["shield"], "none", result)

    def test_cold_unknown_is_not_denial(self):
        self.f.arm_and_kill(300, "Maps", "Messages")
        result = self.f.host("enter", auth="notDetermined")
        self.active(result)
        self.assertGreater(result["remaining"], 295)
        self.assertEqual(result["allow"], ["Maps", "Messages"])
        self.assertIn("error", self.f.host("arm", 300, "Maps", auth="notDetermined"))
        self.active(self.f.host("inspect"))

    def test_confirmed_revocation_and_reselection(self):
        self.f.arm_and_kill(300, "Maps")
        self.active(self.f.host("enter", auth="approvedWithDataAccess"))
        result = self.f.host("enter", auth="denied")
        self.released(result)
        self.assertEqual(result["registered"], 0)
        self.assertIn("error", self.f.host("arm", 300, "Maps", auth="denied"))
        self.assertIn("error", self.f.host("arm", 300))
        self.assertEqual(self.f.host("arm", 300, "Messages")["allow"], ["Messages"])

    def test_cold_refresh_outcomes(self):
        for outcome in ("unavailable", "approved", "denied"):
            with self.subTest(outcome=outcome):
                if outcome == "unavailable":
                    self.f.arm_and_kill(300, "Maps")
                self.f.env["ZEN_REVIEW_REFRESH"] = outcome
                result = self.f.host("enter", auth="notDetermined")
                self.assertEqual(result["requests"], 1)
                if outcome == "denied":
                    self.released(result)
                else:
                    self.active(result)

    def test_first_use_needs_explicit_permission(self):
        self.f.env["ZEN_REVIEW_REFRESH"] = "approved"
        first = self.f.host("enter", auth="notDetermined")
        self.assertEqual(first["requests"], 0)
        self.released(first)

    def test_ignored_write_is_rolled_back(self):
        result = self.f.host("arm", 300, "Maps", ignore=True)
        self.assertIn("error", result)
        self.assertNotIn("startReturned", result)
        self.assertEqual(result["registered"], 0)
        self.released(self.f.host("inspect"))

    def test_rollback_only_new_rule(self):
        self.f.host("arm", 300, "Maps", "Messages")
        bad = self.f.host("arm", 960, "Maps", ignore=True)
        self.assertIn("error", bad)
        self.active(bad)
        self.assertEqual(bad["allow"], ["Maps", "Messages"])

    def test_store_inactive(self):
        (self.data / "active.json").write_text("false")
        self.f.env["ZEN_REVIEW_DISABLE"] = "1"
        bad = self.f.host("arm", 300, "Maps")
        self.assertIn("error", bad)
        self.released(bad)
        del self.f.env["ZEN_REVIEW_DISABLE"]
        self.active(self.f.host("arm", 300, "Maps"))
        self.assertTrue(json.loads((self.data / "active.json").read_text()))

    def test_exception_limit_and_disjoint_overlap(self):
        for count in (0, 51):
            result = self.f.host("arm", 300, *[f"App{i}" for i in range(count)])
            self.assertIn("error", result)
            self.released(result)
        result = self.f.host("arm", 300, *[f"App{i}" for i in range(50)])
        self.assertEqual(len(result["allow"]), 50)
        bad = self.f.host("arm", 960, "Other")
        self.assertIn("error", bad)
        self.active(bad)
        self.assertEqual(bad["allow"], result["allow"])

    def test_active_rules_intersect_and_expire_independently(self):
        self.f.host("arm", 300, "Maps", "Messages")
        b = self.f.host("arm", 960, "Maps", "Phone")
        self.assertEqual(b["allow"], ["Maps"])
        self.active(b, count=2, registered=4)
        self.f.host("clock", 301, 301, 300)
        self.f.callback("primary-end")
        c = self.f.host("enter")
        self.active(c)
        self.assertEqual(c["allow"], ["Maps", "Phone"])

    def test_registration_failure_preserves_previous(self):
        self.f.host("arm", 300, "Maps", "Messages")
        for stage in ("primary", "backup"):
            bad = self.f.host("arm", 960, "Maps", failure=stage)
            self.assertIn("error", bad)
            self.active(bad)
            self.assertEqual(bad["allow"], ["Maps", "Messages"])

    def test_monitor_accepted_but_not_recorded(self):
        self.f.env["ZEN_REVIEW_DROP"] = "backup"
        bad = self.f.host("arm", 300, "Maps")
        self.assertIn("error", bad)
        self.released(bad)
        self.assertEqual(bad["registered"], 0)

    def test_reboot_grid_and_before_deadline(self):
        grid = json.loads(subprocess.check_output([self.f.root / "grid"]))
        self.assertEqual(len(grid), 96)
        for case in grid:
            self.assertEqual(case["remainingAtEnd"], 0, case)
            self.assertEqual(case["remainingAtEndPlus60IfNoEarlierCallback"], 0, case)
        for origin in (60, 600):
            self.assertEqual(self.f.host("probe-time", 300, origin, 299, 199)["timing"]["remaining"], 1)

    def test_calendar_and_repeated_clock_corrections(self):
        for zone in ("Asia/Shanghai", "America/New_York", "Europe/Berlin", "Pacific/Apia"):
            with self.subTest(zone=zone):
                output = subprocess.check_output(
                    [self.f.root / "boundaries"], text=True, env=dict(self.f.env, TZ=zone), timeout=20,
                )
                self.assertIn("PASS 72 windows, 4320 clock sequences", output)
                self.assertIn(zone, output)

    def test_forward_and_backward_changes(self):
        for wall_elapsed, current, expected in ((700, 65, 0), (-100, 180, 180), (-300, 360, 0)):
            actual = self.f.host("probe-time", 300, 60, wall_elapsed, current)
            self.assertEqual(actual["timing"]["remaining"], expected)

    def test_reboot_deadline_all_recovery_paths(self):
        for entry in ("primary-end", "shield-button", "backup-start", "backup-end", "foreground"):
            with self.subTest(entry=entry):
                self.f.host("arm", 300, "Maps")
                self.f.host("clock", 300.5, 140, 300)
                if entry == "foreground":
                    self.f.host("enter", auth="notDetermined")
                else:
                    self.f.callback(entry)
                self.released(self.f.host("inspect"))

    def test_early_button_and_missing_callbacks(self):
        self.f.host("arm", 300, "Maps")
        self.assertEqual(self.f.callback("shield-button")["stdout"], "response=close")
        self.active(self.f.host("inspect"))
        self.f.host("clock", 301, 301, 300)
        stale = self.f.host("inspect")
        self.assertEqual(stale["readOnlyPhase"], "RECOVERING")
        self.active(stale)
        self.f.callback("shield-button")
        self.released(self.f.host("inspect"))

    def test_failed_clear_deactivates_store_and_preserves_retries(self):
        self.f.host("arm", 300, "Maps")
        self.f.host("clock", 301, 301, 300)
        self.f.env["ZEN_REVIEW_IGNORE_CLEAR"] = "1"
        result = self.f.host("enter")
        self.assertEqual(result["modelPhase"], "RECOVERING")
        self.assertEqual(result["registered"], 2)
        self.assertFalse(json.loads((self.data / "active.json").read_text()))
        self.assertEqual(self.f.callback("shield-button")["stdout"], "response=openParentalControlsApp")
        del self.f.env["ZEN_REVIEW_IGNORE_CLEAR"]
        self.f.callback("backup-start")
        self.released(self.f.host("inspect"))
        self.active(self.f.host("arm", 300, "Messages"))
        self.assertTrue(json.loads((self.data / "active.json").read_text()))

    def test_extension_lock_contention(self):
        self.f.host("arm", 300, "Maps")
        self.f.host("clock", 301, 301, 300)
        with self.f.alive("hold-lock") as (_, ready):
            self.assertEqual(ready.strip(), "LOCKED")
            self.assertIn("Failed to reconcile", self.f.callback("primary-end")["stderr"])
            result = self.f.callback("shield-button")
            self.assertEqual(result["stdout"], "response=openParentalControlsApp")
        self.f.callback("backup-start")
        self.released(self.f.host("inspect"))

    def test_registration_repair(self):
        self.f.host("arm", 300, "Maps")
        for item in ("backup", "primary"):
            self.f.host("registered-no-" + item)
            repaired = self.f.host("enter")
            self.active(repaired)
            self.assertTrue(any("REPAIRED" in e for e in repaired["events"]))
        self.f.host("registered-no-primary")
        self.f.host("registered-no-backup")
        self.active(self.f.host("enter", auth="notDetermined"), registered=0)
        self.active(self.f.host("enter"))
        self.f.callback("primary-end")
        early = self.f.host("inspect")
        self.active(early)
        self.assertTrue(any("backup unverified" in e for e in early["events"]))

    def test_registration_unrepairable_fails_safe(self):
        self.f.host("arm", 300, "Maps")
        self.f.host("registered-no-backup")
        failed = self.f.host("enter", failure="backup")
        self.released(failed)
        self.assertEqual(failed["phase"], "FAILED_SAFE")
        self.assertEqual(failed["registered"], 0)

    def test_corruption_fails_safe(self):
        self.f.host("arm", 300, "Maps")
        self.f.host("corrupt-ledger")
        self.f.callback("primary-end")
        result = self.f.host("inspect")
        self.released(result)
        self.assertEqual(result["phase"], "FAILED_SAFE")

    def test_valid_json_with_unsafe_interval_fails_safe(self):
        self.f.host("arm", 300, "Maps")
        path = self.data / "sessions-v1.json"
        data = json.loads(path.read_text())
        data["sessions"][0]["endTime"] += 86400
        path.write_text(json.dumps(data))
        self.f.callback("shield-button")
        self.released(self.f.host("inspect"))

    def test_extension_can_run_during_registration(self):
        self.f.env["ZEN_REVIEW_PAUSE"] = "primary"
        with self.f.alive("arm", 300, "Maps") as (child, line):
            self.assertEqual(line.strip(), "REGISTERED")
            callback = self.f.callback("primary-start")
            self.assertNotIn("Failed", callback["stderr"])
            pending = self.f.host("inspect")
            self.assertEqual(pending["pending"], 1)
            self.assertEqual(pending["shield"], "none")
            output, _ = child.communicate("continue\n", timeout=5)
            result = json.loads(output)
            self.active(result)
            self.assertEqual(child.wait(timeout=5), 0)

    def test_kill_during_registration_never_enforces_orphan(self):
        self.f.env["ZEN_REVIEW_PAUSE"] = "primary"
        with self.f.alive("arm", 300, "Maps") as (child, line):
            self.assertEqual(line.strip(), "REGISTERED")
            child.kill()
            child.wait(timeout=5)
        self.assertEqual(self.f.host("inspect")["shield"], "none")
        path = self.data / "sessions-v1.json"
        state = json.loads(path.read_text())
        pending = state["pending"][0]
        pending["startTime"] -= 61
        pending["endTime"] -= 61
        pending["continuousStart"] -= 61
        path.write_text(json.dumps(state))
        after = self.f.host("enter", auth="notDetermined")
        self.released(after)
        self.assertEqual(after["registered"], 0)

    def test_erasing_history_cannot_end_session(self):
        self.f.host("arm", 300, "Maps")
        erased = self.f.host("erase-history")
        self.active(erased)
        self.assertEqual(erased["events"], [])

    def test_all_durations_and_monitors(self):
        for duration in (30, 60, 180, 300, 960, 1800, 3600, 5400, 7200):
            with self.subTest(duration=duration):
                result = self.f.host("arm", duration, "Maps")
                self.active(result)
                self.assertGreater(result["authorizationReadsOnMainActor"], 0)
                self.assertLessEqual(duration - 1, result["remaining"])
                self.assertLessEqual(result["remaining"], duration + 1)
                self.assertAlmostEqual(result["primaryDuration"], max(960, duration), delta=1)
                self.assertEqual(result["backupOffset"], 60)
                self.f.host("clock", duration + 1, duration + 1, duration)
                self.released(self.f.host("enter", auth="notDetermined"))


if __name__ == "__main__":
    unittest.main()
