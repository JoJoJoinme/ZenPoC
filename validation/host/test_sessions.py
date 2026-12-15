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

    def test_unencodable_selection_fails_before_admission(self):
        bad = self.f.host("arm", 300, "Unencodable", failure="selection")
        self.assertIn("error", bad)
        self.assertEqual(bad["registered"], 0)
        self.released(bad)
        prior = self.f.host("arm", 960, "Maps", "Messages")
        bad = self.f.host("arm", 300, "Maps", "Unencodable", failure="selection")
        self.assertIn("error", bad)
        self.assertEqual(bad["deadline"], prior["deadline"])
        self.assertEqual(bad["allow"], prior["allow"])
        self.active(bad)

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
                self.assertEqual(result["backupOffset"], 45)
                self.f.host("clock", duration + 1, duration + 1, duration)
                self.released(self.f.host("enter", auth="notDetermined"))


class HardFocusTests(unittest.TestCase):
    def setUp(self):
        self.f = Fixture(os.environ["ZEN_BUILD"])
        self.addCleanup(self.f.close)
        self.data = Path(self.f.tmp.name)
        self.ledger = self.data / "sessions-v1.json"
        self.f.env.update(ZEN_REVIEW_HARD="1", ZEN_REVIEW_STRICT="1")

    def hard(self, result, strict=True):
        self.assertEqual(result["phase"], "LOCKED", result)
        self.assertEqual((result["mode"], result["shield"], result["allow"]), ("hard", "allExcept", []))
        self.assertEqual((result["domains"], result["filter"]), ("all", "all"))
        self.assertEqual((result["automaticTime"], result["denyRemoval"]), (strict, strict))
        self.assertTrue(result["storeActive"])
        self.assertEqual(result["registered"], 2)

    def released(self, result):
        self.assertEqual((result["domains"], result["filter"], result["shield"]), ("none",) * 3)
        self.assertFalse(result["automaticTime"] or result["denyRemoval"])
        self.assertEqual(result["storedCount"] + result["pending"], 0)

    def test_requires_authorization_and_explicit_mode(self):
        for auth in ("notDetermined", "denied"):
            bad = self.f.host("arm", 300, auth=auth)
            self.assertIn("error", bad)
            self.released(bad)
        self.assertIn("error", self.f.host("arm", 300, "Maps"))
        self.f.env.pop("ZEN_REVIEW_HARD")
        self.assertIn("error", self.f.host("arm", 300))
        self.released(self.f.host("inspect"))

    def test_web_limits_independent_of_strict_protection(self):
        self.f.env.pop("ZEN_REVIEW_STRICT")
        self.hard(self.f.arm_and_kill(300), strict=False)
        self.hard(self.f.host("enter", auth="notDetermined"), strict=False)
        revoked = self.f.host("enter", auth="denied")
        self.released(revoked)
        self.assertNotIn("interruptedUntil", revoked)

    def test_expiry_clears_every_setting_and_next_custom_does_not_filter(self):
        for seconds, route in zip((300, 960, 1800, 3600, 5400, 7200),
                                  ("primary-end", "backup-will-start", "backup-start",
                                   "web-domain", "shield-button", "foreground")):
            with self.subTest(route=route):
                self.hard(self.f.arm_and_kill(seconds))
                self.f.callback("web-domain")
                self.hard(self.f.host("inspect"))
                self.f.host("clock", seconds + 1, seconds + 1, seconds)
                if route != "foreground":
                    self.f.callback(route)
                    self.released(self.f.host("inspect"))
                self.released(self.f.host("enter"))
        self.f.env.pop("ZEN_REVIEW_HARD")
        result = self.f.host("arm", 300, "Maps")
        self.assertEqual(result["allow"], ["Maps"])
        self.assertEqual((result["domains"], result["filter"]), ("none", "none"))

    def test_missing_web_or_app_rule_aborts_entire_start(self):
        for key in ("domains", "filter", "shield"):
            with self.subTest(key=key):
                self.f.env["ZEN_REVIEW_IGNORE_WEB"] = key
                result = self.f.host("arm", 300, ignore=key == "shield")
                self.assertIn("Hard 专注没有开始", result["error"])
                self.assertNotIn("startReturned", result)
                self.released(result)
                self.assertEqual(result["registered"], 0)

    def test_unconfirmed_web_release_keeps_backup_and_retries(self):
        for key in ("domains", "filter"):
            with self.subTest(key=key):
                self.hard(self.f.host("arm", 300))
                self.f.host("clock", 301, 301, 300)
                self.f.env["ZEN_REVIEW_IGNORE_WEB_CLEAR"] = key
                result = self.f.host("enter")
                self.assertEqual(result["modelPhase"], "RECOVERING")
                self.assertFalse(result["storeActive"])
                self.assertEqual(result[key], "all")
                self.assertEqual(result["registered"], 2)
                del self.f.env["ZEN_REVIEW_IGNORE_WEB_CLEAR"]
                self.f.callback("backup-will-start")
                self.released(self.f.host("inspect"))
                self.assertEqual(self.f.host("enter")["registered"], 0)

    def test_monitor_repairs_lost_web_coverage_and_rejects_exceptions(self):
        first = self.f.arm_and_kill(300)
        (self.data / "domains.json").unlink()
        (self.data / "filter.json").write_text(json.dumps({"all": {"except": ["example.org"]}}))
        self.assertEqual(self.f.host("inspect")["readOnlyPhase"], "RECOVERING")
        self.f.callback("primary-start")
        after = self.f.host("inspect")
        self.hard(after)
        self.assertEqual(after["deadline"], first["deadline"])

    def test_web_write_crash_before_or_after_deadline(self):
        for key in ("domains", "filter"):
            with self.subTest(key=key):
                self.f.kill_after_write("set-" + key, "arm", 300)
                pending = self.f.host("inspect")
                self.assertEqual(pending["registered"], 2)
                self.f.callback("primary-start")
                recovered = self.f.host("inspect")
                self.hard(recovered)
                self.assertEqual(recovered["deadline"], pending["deadline"])
                self.f.host("clock", 301, 301, 300)
                self.f.kill_after_write("clear-" + key, "primary-end", binary="extension")
                partial = self.f.host("inspect")
                self.assertEqual(partial["readOnlyPhase"], "RECOVERING")
                self.assertFalse(partial["storeActive"])
                self.f.callback("backup-start")
                self.released(self.f.host("inspect"))
                self.assertEqual(self.f.host("enter")["registered"], 0)

    def test_revoked_hard_cannot_be_replayed_after_partial_clear(self):
        for key in ("domains", "filter"):
            with self.subTest(key=key):
                self.hard(self.f.host("arm", 300))
                self.f.kill_after_write("clear-" + key, "enter", auth="denied")
                state = json.loads(self.ledger.read_text())
                self.assertEqual(state["sessions"], [])
                self.assertEqual(state["interrupted"]["focusMode"], "hard")
                self.f.callback("primary-start")
                self.released(self.f.host("inspect"))
                self.f.host("clock", 301, 301, 300, -1)
                self.released(self.f.host("enter"))

    def test_revocation_preserves_original_mode_and_deadline_only(self):
        first = self.f.arm_and_kill(300)
        revoked = self.f.host("enter", auth="denied")
        self.released(revoked)
        self.assertEqual(revoked["interruptedMode"], "hard")
        self.assertEqual(revoked["interruptedTokens"], 0)
        self.released(self.f.host("enter"))
        self.f.env.pop("ZEN_REVIEW_HARD")
        self.assertIn("error", self.f.host("resume", 960, "Maps"))
        self.f.env["ZEN_REVIEW_HARD"] = "1"
        self.assertIn("error", self.f.host("resume-standard", 300))
        self.assertIn("error", self.f.host("resume-stale", 300))
        self.f.env["ZEN_REVIEW_IGNORE_WEB"] = "filter"
        failed = self.f.host("resume", 960)
        self.released(failed)
        self.assertEqual(failed["interruptedUntil"], first["deadline"])
        self.f.env.pop("ZEN_REVIEW_IGNORE_WEB")
        resumed = self.f.host("resume", 7200)
        self.hard(resumed)
        self.assertEqual(resumed["deadline"], first["deadline"])

    def test_legacy_empty_selection_cannot_become_hard(self):
        self.f.env.pop("ZEN_REVIEW_HARD")
        self.f.host("arm", 300, "Maps")
        state = json.loads(self.ledger.read_text())
        del state["sessions"][0]["focusMode"]
        self.ledger.write_text(json.dumps(state))
        custom = self.f.host("enter")
        self.assertEqual(custom["mode"], "custom")
        self.assertEqual(custom["allow"], ["Maps"])
        self.assertEqual((custom["domains"], custom["filter"]), ("none", "none"))
        state["sessions"][0]["allowedApplications"] = []
        self.ledger.write_text(json.dumps(state))
        self.f.callback("primary-start")
        self.released(self.f.host("inspect"))

    def test_never_stack_hard_or_upgrade_custom_interruption(self):
        self.f.env.pop("ZEN_REVIEW_HARD")
        first = self.f.host("arm", 300, "Maps")
        self.f.env["ZEN_REVIEW_HARD"] = "1"
        bad = self.f.host("arm", 300)
        self.assertIn("error", bad)
        self.assertEqual(bad["allow"], ["Maps"])
        self.assertEqual(bad["deadline"], first["deadline"])
        self.released(self.f.host("enter", auth="denied"))
        self.assertIn("error", self.f.host("resume", 300))
        self.f.host("clock", 301, 301, 300, -1)
        self.released(self.f.host("enter"))
        self.hard(self.f.host("arm", 300))
        self.assertIn("error", self.f.host("arm", 300))
        self.f.env.pop("ZEN_REVIEW_HARD")
        self.assertIn("error", self.f.host("arm", 300, "Maps"))
        self.hard(self.f.host("inspect"))


class StrictTests(unittest.TestCase):
    """Exercise the device-wide requests without granting them on any device."""

    def setUp(self):
        self.f = Fixture(os.environ["ZEN_BUILD"])
        self.addCleanup(self.f.close)
        self.f.env["ZEN_REVIEW_STRICT"] = "1"
        self.data = Path(self.f.tmp.name)
        self.ledger = self.data / "sessions-v1.json"

    def guards(self, result, strict=True, shield=True):
        self.assertEqual(result["denyRemoval"], strict, result)
        self.assertEqual(result["automaticTime"], strict, result)
        self.assertEqual(result["shield"], "allExcept" if shield else "none", result)
        if shield:
            self.assertTrue(result["storeActive"], result)
        else:
            self.assertEqual(result["storedCount"], 0, result)
        return result

    def released(self, result):
        return self.guards(result, strict=False, shield=False)

    def arm(self, seconds=300):
        result = self.f.arm_and_kill(seconds, "Maps", "Messages")
        self.assertEqual(result["registered"], 2)
        self.assertTrue(result["strict"])
        return self.guards(result)

    def interrupt(self):
        original = self.arm()
        value = self.released(self.f.host("enter", auth="denied"))
        self.assertEqual(value["phase"], "INTERRUPTED")
        self.assertEqual(value["interruptedTokens"], 0)
        self.assertEqual(value["registered"], 0)
        self.assertEqual(value["interruptedUntil"], original["deadline"])
        return original["deadline"]

    def test_every_duration_cleans_all_three_settings(self):
        for minutes in (5, 16, 30, 60, 90, 120):
            with self.subTest(minutes=minutes):
                seconds = minutes * 60
                self.arm(seconds)
                for name in ("primary", "backup"):
                    self.assertEqual(json.loads((self.data / (name + "-warning.json")).read_text()), 30)
                offset = self.f.host("inspect")["backupOffset"]
                self.assertEqual(offset, 45)
                self.assertEqual(offset - json.loads((self.data / "backup-warning.json").read_text()), 15)
                self.f.host("clock", seconds + 0.2, 40, seconds)
                self.f.callback("primary-end")
                self.released(self.f.host("inspect"))
                self.assertFalse((self.data / "remove.json").exists())
                self.assertFalse((self.data / "automatic.json").exists())
                self.assertEqual(self.f.host("enter")["registered"], 0)

    def test_strict_is_never_silently_downgraded(self):
        for key in ("remove", "automatic", "shield"):
            with self.subTest(key=key):
                self.f.env["ZEN_REVIEW_IGNORE_GUARD"] = key
                failed = self.released(self.f.host("arm", 300, "Maps", ignore=key == "shield"))
                self.assertNotIn("startReturned", failed)
                self.assertIn("严格专注没有开始", failed["error"])
                self.assertEqual(failed["registered"], 0)

    def test_release_must_also_verify_device_wide_flags(self):
        for key in ("remove", "automatic"):
            with self.subTest(key=key):
                self.arm()
                self.f.host("clock", 302, 302, 300)
                self.f.env["ZEN_REVIEW_IGNORE_GUARD_CLEAR"] = key
                result = self.f.host("enter")
                self.assertEqual(result["modelPhase"], "RECOVERING")
                self.assertFalse(result["storeActive"])
                self.assertEqual(result["shield"], "none")
                self.assertTrue(result["denyRemoval"] or result["automaticTime"])
                self.assertEqual(result["registered"], 2)
                del self.f.env["ZEN_REVIEW_IGNORE_GUARD_CLEAR"]
                self.f.callback("backup-will-start")
                self.released(self.f.host("enter"))

    def test_legacy_sessions_do_not_gain_wider_powers(self):
        self.f.env.pop("ZEN_REVIEW_STRICT")
        self.f.arm_and_kill(300, "Maps")
        state = json.loads(self.ledger.read_text())
        del state["sessions"][0]["strictProtection"]
        self.ledger.write_text(json.dumps(state))
        self.guards(self.f.host("enter"), strict=False)
        self.f.callback("primary-start")
        self.guards(self.f.host("inspect"), strict=False)

    def test_strict_expiry_keeps_ordinary_shield_and_releases_guards(self):
        self.arm()
        self.f.env.pop("ZEN_REVIEW_STRICT")
        combined = self.guards(self.f.host("arm", 960, "Maps", "Phone"))
        self.assertEqual(combined["allow"], ["Maps"])
        self.f.host("clock", 301, 301, 300)
        self.f.callback("primary-end")
        remaining = self.guards(self.f.host("enter"), strict=False)
        self.assertEqual(remaining["allow"], ["Maps", "Phone"])
        self.assertEqual(remaining["registered"], 2)

    def test_other_rules_cannot_weaken_strict_session(self):
        self.arm()
        self.f.env.pop("ZEN_REVIEW_STRICT")
        self.guards(self.f.host("arm", 960, "Maps"))
        self.f.host("clock", 961, 961, 960, 1)
        current = self.guards(self.f.host("enter"))
        self.assertEqual(current["allow"], ["Maps", "Messages"])
        self.assertEqual(current["registered"], 2)

    def test_stuck_guard_is_deactivated_before_restoring_ordinary_policy(self):
        self.arm()
        self.f.env.pop("ZEN_REVIEW_STRICT")
        self.guards(self.f.host("arm", 960, "Maps", "Phone"))
        self.f.host("clock", 301, 301, 300)
        self.f.env["ZEN_REVIEW_IGNORE_GUARD_CLEAR"] = "remove"
        self.f.callback("primary-end")
        partial = self.f.host("inspect")
        self.assertFalse(partial["storeActive"])
        self.assertEqual(partial["readOnlyPhase"], "RECOVERING")
        self.assertTrue(partial["denyRemoval"])
        self.assertFalse(partial["strict"])
        del self.f.env["ZEN_REVIEW_IGNORE_GUARD_CLEAR"]
        current = self.guards(self.f.host("enter"), strict=False)
        self.assertEqual(current["allow"], ["Maps", "Phone"])
        self.assertEqual(current["registered"], 2)

    def test_failed_upgrade_keeps_original_ordinary_policy(self):
        self.f.env.pop("ZEN_REVIEW_STRICT")
        self.guards(self.f.host("arm", 960, "Maps", "Phone"), strict=False)
        self.f.env.update(ZEN_REVIEW_STRICT="1", ZEN_REVIEW_IGNORE_GUARD="automatic")
        result = self.guards(self.f.host("arm", 300, "Maps"), strict=False)
        self.assertIn("error", result)
        self.assertEqual(result["registered"], 2)
        self.assertEqual(result["allow"], ["Maps", "Phone"])

    def test_revocation_purges_tokens_and_requires_explicit_resume(self):
        deadline = self.interrupt()
        self.assertNotIn("Maps", self.ledger.read_text())
        self.assertNotIn("Messages", self.ledger.read_text())
        self.f.env["ZEN_REVIEW_REFRESH"] = "approved"
        cold = self.released(self.f.host("enter", auth="notDetermined"))
        self.assertEqual(cold["requests"], 0)
        self.assertEqual(self.f.host("erase-history")["interruptedUntil"], deadline)
        for op in ("arm", "resume-standard", "resume-stale"):
            denied = self.released(self.f.host(op, 30, "Phone"))
            self.assertIn("error", denied)
            self.assertEqual(denied["interruptedUntil"], deadline)
        self.assertIn("error", self.f.host("resume", 300, "Phone", auth="denied"))
        self.assertIn("error", self.f.host("resume", 300))
        active = self.guards(self.f.host("resume", 7200, "Phone"))
        self.assertEqual(active["allow"], ["Phone"])
        self.assertNotIn("interruptedUntil", active)
        self.assertEqual(active["deadline"], deadline)
        self.assertEqual(self.f.host("enter", auth="denied")["interruptedUntil"], deadline)
        self.assertEqual(self.f.host("resume", 30, "Phone")["deadline"], deadline)

    def test_corrupt_interruption_cannot_reuse_tokens(self):
        self.interrupt()
        state = json.loads(self.ledger.read_text())
        state["interrupted"]["allowedApplications"] = ["OldApp"]
        self.ledger.write_text(json.dumps(state))
        self.f.callback("shield-button")
        failed = self.released(self.f.host("inspect"))
        self.assertEqual(failed["phase"], "FAILED_SAFE")
        self.assertNotIn("OldApp", self.ledger.read_text())

    def test_failed_resume_does_not_delete_interruption(self):
        deadline = self.interrupt()
        for failure in ("backup", "shield"):
            value = self.released(self.f.host("resume", 300, "Phone", failure=failure, ignore=failure == "shield"))
            self.assertIn("error", value)
            self.assertEqual(value["interruptedUntil"], deadline)
            self.assertEqual(value["phase"], "INTERRUPTED")
            self.assertEqual(value["registered"], 0)
        self.guards(self.f.host("resume", 300, "Phone"))

    def test_late_resume_cannot_create_a_new_timer(self):
        self.interrupt()
        self.f.host("clock", 285, 285, 300, -1)
        self.assertIn("error", self.released(self.f.host("resume", 7200, "Maps")))
        self.f.host("clock", 302, 302, 300, -1)
        state = self.released(self.f.host("enter"))
        self.assertEqual(state["phase"], "FAILED_SAFE")
        self.assertNotIn("interruptedUntil", state)
        self.assertIn("error", self.released(self.f.host("resume", 7200, "Maps")))
        self.guards(self.f.host("arm", 300, "Maps"))

    def test_cold_uncertain_authorization_never_means_revocation(self):
        self.arm()
        self.guards(self.f.host("enter", auth="notDetermined"))
        self.f.env["ZEN_REVIEW_REFRESH"] = "denied"
        result = self.released(self.f.host("enter", auth="notDetermined"))
        self.assertEqual(result["phase"], "INTERRUPTED")
        self.assertEqual(result["interruptedTokens"], 0)

    def test_extension_reapplies_missing_guards_after_reboot_model(self):
        original = self.arm()
        data = json.loads(self.ledger.read_text())
        for key in ("continuousStart", "lastContinuousObservation"):
            data["sessions"][0][key] += 1000000
        self.ledger.write_text(json.dumps(data))
        for name in ("remove", "automatic", "shield"):
            (self.data / (name + ".json")).unlink()
        (self.data / "active.json").write_text("false")
        self.assertEqual(self.f.host("inspect")["readOnlyPhase"], "RECOVERING")
        self.f.callback("primary-start")
        after = self.guards(self.f.host("inspect"))
        self.assertTrue(any("CLOCK_REANCHOR" in e for e in after["events"]))
        self.assertEqual(after["deadline"], original["deadline"])
        self.assertLessEqual(after["remaining"], original["remaining"])

    @unittest.skipIf(os.geteuid() == 0, "root bypasses file permissions")
    def test_pre_unlock_access_error_never_clears_live_store(self):
        self.arm()
        data = self.ledger.read_bytes()
        self.ledger.chmod(0)
        try:
            self.assertIn("Failed to reconcile", self.f.callback("primary-start")["stderr"])
            self.assertIn("openParentalControlsApp", self.f.callback("shield-button")["stdout"])
        finally:
            self.ledger.chmod(0o600)
        self.assertEqual(data, self.ledger.read_bytes())
        self.guards(self.f.host("inspect"))
        self.f.host("clock", 301, 30, 300)
        self.f.callback("primary-start")
        self.released(self.f.host("inspect"))

    def test_after_boot_registry_recovers_from_transient_failure(self):
        old = self.arm()
        self.f.host("registered-no-backup")
        self.f.host("registered-no-primary")
        self.f.env["ZEN_REVIEW_TRANSIENT"] = "backup"
        restored = self.guards(self.f.host("enter"))
        self.assertEqual(restored["registered"], 2)
        self.assertEqual(restored["deadline"], old["deadline"])
        self.assertTrue((self.data / "backup-transient.json").exists())
        self.assertTrue(any("REPAIRED" in e for e in restored["events"]))

    def test_no_viable_monitors_prioritize_recovery(self):
        self.arm()
        self.f.host("registered-no-primary")
        self.f.host("registered-no-backup")
        after = self.released(self.f.host("enter", failure="primary"))
        self.assertEqual(after["phase"], "FAILED_SAFE")
        self.assertEqual(after["registered"], 0)

    def test_early_warnings_never_release_and_late_warnings_cleanup(self):
        for entry in ("primary-will-end", "primary-will-start", "backup-will-start", "backup-will-end"):
            with self.subTest(callback=entry):
                self.arm()
                self.f.host("clock", 269, 269, 300)
                self.f.callback(entry)
                self.guards(self.f.host("inspect"))
                self.f.host("clock", 330, 140, 300)
                self.f.callback(entry)
                self.released(self.f.host("inspect"))

    def test_interruption_cannot_be_reimposed_by_stale_callback(self):
        self.arm()
        old = (self.data / "monitors.json").read_bytes()
        self.released(self.f.host("enter", auth="denied"))
        (self.data / "monitors.json").write_bytes(old)
        for event in ("primary-start", "primary-end", "backup-will-start", "backup-start", "shield-button"):
            self.f.callback(event)
            after = self.released(self.f.host("inspect"))
            self.assertEqual(after["phase"], "INTERRUPTED")
            self.assertEqual(after["interruptedTokens"], 0)

    def test_evidence_names_the_actual_expiry_source(self):
        for method, expected, extra in [
            ("primary-end", "监控扩展收到系统回调", 1),
            ("backup-will-start", "系统发来备用预警", 15),
            ("backup-start", "系统启动备用监控", 45),
            ("shield-button", "点屏蔽页按钮后核对", 90),
            ("enter", "Zen 主程序核对", 125),
        ]:
            with self.subTest(method=method):
                self.arm()
                self.assertIn("尚未结束", self.f.host("inspect")["expirySummary"])
                self.f.host("clock", 300 + extra, 60, 300)
                # A read-only query cannot repair a missed deadline.
                self.assertIn("暂不能判断", self.guards(self.f.host("inspect"))["expirySummary"])
                if method == "enter":
                    self.f.host("enter")
                else:
                    self.f.callback(method)
                # A later launch to view the log must not be credited for
                # the extension's work, even when registration is retired.
                self.f.host("enter")
                summary = self.released(self.f.host("inspect"))["expirySummary"]
                self.assertIn(expected, summary)
                self.assertIn(f"截止后约 {extra} 秒", summary)
                self.assertNotRegex(summary, "Maps|Messages|zen.session|自动恢复成功")

    def test_evidence_distinguishes_interruption_and_incomplete_cleanup(self):
        self.interrupt()
        self.assertIn("检测到撤权", self.f.host("inspect")["expirySummary"])
        self.f.host("clock", 301, 301, 300, -1)
        self.f.host("enter")
        self.assertIn("不能记作自动恢复", self.f.host("inspect")["expirySummary"])
        self.arm()
        self.f.host("clock", 301, 301, 300)
        self.f.env["ZEN_REVIEW_IGNORE_GUARD_CLEAR"] = "automatic"
        self.f.callback("primary-end")
        self.assertIn("暂不能判断", self.f.host("inspect")["expirySummary"])

    def test_evidence_never_borrows_an_older_result(self):
        self.arm()
        self.f.host("clock", 304, 30, 300)
        self.f.callback("primary-end")
        self.assertIn("监控扩展", self.f.host("inspect")["expirySummary"])
        self.arm()
        self.f.host("clock", 330, 30, 300)
        self.f.callback("backup-will-start")
        data = json.loads(self.ledger.read_text())
        event = next(e for e in reversed(data["events"]) if e["message"].startswith("EXPIRED "))
        event["message"] = "EXPIRED during commit"
        self.ledger.write_text(json.dumps(data))
        self.assertIn("缺少完整", self.f.host("inspect")["expirySummary"])
        self.f.host("erase-history")
        self.assertIn("缺少完整", self.f.host("inspect")["expirySummary"])

    def test_evidence_reports_early_clock_without_claiming_recovery(self):
        self.arm()
        self.f.host("clock", 200, 301, 300)
        self.f.callback("primary-end")
        summary = self.f.host("inspect")["expirySummary"]
        self.assertIn("比原定截止早", summary)
        self.assertNotIn("通过", summary)

    def test_crash_during_revocation_cannot_replay_invalidated_tokens(self):
        for step in ("deactivate", "clear-shield", "clear-remove", "clear-automatic"):
            with self.subTest(step=step):
                original = self.arm()
                self.f.kill_after_write(step, "enter", auth="denied")
                # Inspect the raw atomic ledger *before* allowing a new
                # process to reconcile. A revoked selection must be gone.
                record = json.loads(self.ledger.read_text())
                self.assertEqual(record["phase"], "INTERRUPTED")
                self.assertFalse(record["sessions"] or record["pending"])
                self.assertEqual(record["interrupted"]["allowedApplications"], [])
                self.assertNotRegex(self.ledger.read_text(), "Maps|Messages")
                # The killed process had no chance to unregister either
                # monitor, so a previously queued callback can still run.
                self.assertEqual(self.f.host("inspect")["registered"], 2)
                self.f.callback("primary-start")
                after = self.released(self.f.host("inspect"))
                self.assertEqual(after["interruptedUntil"], original["deadline"])
                self.assertEqual(after["interruptedTokens"], 0)
                self.assertEqual(after["readOnlyPhase"], "INTERRUPTED")
                self.assertEqual(self.f.host("enter")["registered"], 0)
                self.f.host("clock", 301, 301, 300, -1)
                self.released(self.f.host("enter", auth="denied"))

    def test_crash_mid_expiry_can_be_finished_by_backup_without_opening_zen(self):
        for step in ("deactivate", "clear-shield", "clear-remove", "clear-automatic"):
            for wake in ("backup-will-start", "backup-start"):
                with self.subTest(step=step, wake=wake):
                    self.arm()
                    self.f.host("clock", 301, 301, 300)
                    self.f.kill_after_write(step, "primary-end", binary="extension")
                    partial = self.f.host("inspect")
                    self.assertEqual(partial["readOnlyPhase"], "RECOVERING")
                    self.assertFalse(partial["storeActive"])
                    self.assertEqual(partial["registered"], 2)
                    self.assertEqual(partial["storedCount"], 1)
                    elapsed = 315 if wake == "backup-will-start" else 345
                    self.f.host("clock", elapsed, 50, 300)
                    self.assertFalse(self.f.callback(wake)["stderr"])
                    after = self.released(self.f.host("inspect"))
                    self.assertEqual(after["readOnlyPhase"], "UNLOCKED")
                    self.assertIn("备用", after["expirySummary"])
                    self.assertNotRegex(self.ledger.read_text(), "Maps|Messages")
                    self.assertEqual(self.f.host("enter")["registered"], 0)

    def test_crash_during_guard_install_keeps_both_wakes_and_the_deadline(self):
        for step in ("set-remove", "set-automatic", "set-shield"):
            with self.subTest(step=step):
                self.f.kill_after_write(step, "arm", 960, "Phone")
                partial = self.f.host("inspect")
                self.assertEqual(partial["registered"], 2)
                self.assertEqual(partial["storedCount"], 1)
                self.assertEqual(partial["pending"], 0)
                self.assertTrue(partial["strict"])
                self.f.callback("primary-start")
                restored = self.guards(self.f.host("inspect"))
                self.assertEqual(restored["deadline"], partial["deadline"])
                self.assertEqual(restored["allow"], ["Phone"])
                self.f.host("clock", 975, 44, 960)
                self.f.callback("backup-will-start")
                self.released(self.f.host("inspect"))
                self.assertEqual(self.f.host("enter")["registered"], 0)

    def test_boot_repair_crash_is_recoverable_before_and_after_deadline(self):
        for step in ("set-remove", "set-automatic", "set-shield", "activate"):
            for past in (False, True):
                with self.subTest(step=step, past=past):
                    original = self.arm()
                    for key in ("remove", "automatic", "shield"):
                        (self.data / (key + ".json")).unlink()
                    (self.data / "active.json").write_text("false")
                    self.f.kill_after_write(step, "primary-start", binary="extension")
                    partial = self.f.host("inspect")
                    self.assertEqual(partial["deadline"], original["deadline"])
                    if not past:
                        self.f.callback("primary-will-end")
                        restored = self.guards(self.f.host("inspect"))
                        self.assertEqual(restored["deadline"], original["deadline"])
                    self.f.host("clock", 345, 50, 300)
                    self.f.callback("backup-start")
                    self.released(self.f.host("inspect"))
                    self.assertEqual(self.f.host("enter")["registered"], 0)


class BoundaryTests(unittest.TestCase):
    """Changing device authorization and failures in the shared ledger."""

    def setUp(self):
        self.f = Fixture(os.environ["ZEN_BUILD"])
        self.addCleanup(self.f.close)
        self.f.env["ZEN_REVIEW_STRICT"] = "1"
        self.data = Path(self.f.tmp.name)

    def assert_no_store(self, result):
        self.assertEqual(result["shield"], "none", result)
        self.assertFalse(result["automaticTime"] or result["denyRemoval"], result)

    def test_deny_while_adding_rule_invalidates_all_selections(self):
        # Before or after reconcile, before preparing, after registration,
        # and immediately after writing the store. Each read is on MainActor.
        for read in range(1, 6):
            with self.subTest(read=read):
                f = Fixture(os.environ["ZEN_BUILD"])
                self.addCleanup(f.close)
                f.env["ZEN_REVIEW_STRICT"] = "1"
                deadline = f.arm_and_kill(960, "Maps", "Retired")["deadline"]
                monitors = Path(f.tmp.name) / "monitors.json"
                original = monitors.read_bytes()
                f.env["ZEN_REVIEW_DENY_ON_READ"] = str(read)
                denied = f.host("arm", 300, "Maps", "NewChoice")
                self.assertIn("error", denied)
                self.assertEqual(denied["phase"], "INTERRUPTED", denied)
                self.assertEqual(denied["interruptedUntil"], deadline)
                self.assertEqual(denied["interruptedTokens"], 0)
                self.assertEqual(denied["registered"], 0)
                self.assertEqual(denied["pending"], 0)
                self.assert_no_store(denied)
                text = (Path(f.tmp.name) / "sessions-v1.json").read_text()
                for token in ("Maps", "Retired", "NewChoice"):
                    self.assertNotIn(token, text)
                # Deliver an old, already queued event despite deregistration.
                monitors.write_bytes(original)
                f.callback("primary-start")
                self.assert_no_store(f.host("inspect"))

    def test_denial_when_registration_itself_fails(self):
        self.f.arm_and_kill(960, "Maps")
        self.f.env["ZEN_REVIEW_DENY_ON_READ"] = "4"
        failed = self.f.host("arm", 300, "Maps", failure="backup")
        self.assertIn("error", failed)
        self.assertEqual(failed["phase"], "INTERRUPTED")
        self.assert_no_store(failed)
        self.assertEqual(failed["registered"], 0)

    @unittest.skipIf(os.geteuid() == 0, "root bypasses file permissions")
    def test_revocation_when_atomic_replacement_is_not_possible(self):
        for writable in (True, False):
            with self.subTest(previous_file_writable=writable):
                f = Fixture(os.environ["ZEN_BUILD"])
                self.addCleanup(f.close)
                f.env.update(ZEN_REVIEW_STRICT="1", ZEN_REVIEW_GROUP="separate")
                group = Path(f.tmp.name) / "group"
                group.mkdir()
                ledger = group / "sessions-v1.json"
                marker = group / "zen.lock"
                f.arm_and_kill(960, "Retired")
                self.assertEqual(marker.stat().st_size, 0)
                ledger.chmod(0o600 if writable else 0o400)
                group.chmod(0o500)
                try:
                    denied = f.host("enter", auth="denied")
                    self.assertIn("readError", denied)
                    self.assert_no_store(denied)
                    self.assertEqual(marker.stat().st_size, 1)
                    if writable:
                        self.assertEqual(ledger.stat().st_size, 0)
                    else:
                        self.assertIn("Retired", ledger.read_text())
                    self.assertEqual(f.host("inspect")["readOnlyPhase"], "RECOVERING")
                    self.assertIn("Failed to reconcile", f.callback("primary-start")["stderr"])
                    self.assert_no_store(f.host("inspect"))
                finally:
                    group.chmod(0o700)
                    ledger.chmod(0o600)
                self.assertFalse(f.callback("primary-start")["stderr"])
                after = f.host("inspect")
                self.assert_no_store(after)
                self.assertEqual(after["readOnlyPhase"], "FAILED_SAFE")
                self.assertNotIn("Retired", ledger.read_text())
                self.assertEqual(marker.stat().st_size, 0)
                self.assertEqual(f.host("arm", 300, "NewChoice")["allow"], ["NewChoice"])

    def test_restart_with_revocation_marker_before_any_store_change(self):
        # Simulate process death between the marker and atomic replacement.
        self.f.arm_and_kill(300, "Retired")
        marker = self.data / "zen.lock"
        marker.write_bytes(b"\x00")
        previous = (self.data / "sessions-v1.json").read_bytes()
        inspection = self.f.host("inspect")
        self.assertEqual(inspection["readOnlyPhase"], "RECOVERING")
        self.assertEqual((self.data / "sessions-v1.json").read_bytes(), previous)
        self.assertTrue(inspection["denyRemoval"])
        self.f.callback("backup-will-start")
        self.assert_no_store(self.f.host("inspect"))
        self.assertNotIn(b"Retired", (self.data / "sessions-v1.json").read_bytes())
        self.assertEqual(marker.stat().st_size, 0)

    def test_foreground_retires_stale_record_even_if_apple_access_stays_denied(self):
        self.f.arm_and_kill(300, "Retired")
        (self.data / "zen.lock").write_bytes(b"\x00")
        for field in ("shield", "automatic", "remove"):
            (self.data / (field + ".json")).unlink()
        result = self.f.host("enter", auth="denied")
        self.assert_no_store(result)
        self.assertEqual(result["modelPhase"], "FAILED_SAFE")
        self.assertNotIn("Retired", (self.data / "sessions-v1.json").read_text())

    def test_missing_group_or_inaccessible_lock_does_not_pretend_to_start(self):
        self.f.env["ZEN_REVIEW_GROUP"] = "absent"
        result = self.f.host("arm", 300, "Maps")
        self.assertIn("error", result)
        self.assertIn("ledgerReadError", result)
        self.assert_no_store(result)
        self.f.env.pop("ZEN_REVIEW_GROUP")
        (self.data / "zen.lock").mkdir()
        unavailable = self.f.host("enter")
        self.assertIn("readError", unavailable)
        self.assertNotIn("modelPhase", unavailable)
        self.assert_no_store(unavailable)

    def test_missing_schedule_or_invalid_duration_does_not_start(self):
        for seconds in (-1, 0, 29, 7201):
            blocked = self.f.host("arm", seconds, "Maps")
            self.assertIn("error", blocked)
            self.assertTrue(blocked["ready"])
            self.assert_no_store(blocked)
        self.f.env["ZEN_REVIEW_NO_INTERVAL"] = "1"
        blocked = self.f.host("arm", 300, "Maps")
        self.assertIn("error", blocked)
        self.assertEqual(blocked["registered"], 0)
        self.assertEqual(blocked["storedCount"], 0)
        self.assertEqual(blocked["pending"], 0)
        self.assert_no_store(blocked)

    def test_all_shield_routes_check_deadline(self):
        for action in ("shield-button", "category", "web-domain"):
            with self.subTest(action=action):
                self.f.arm_and_kill(300, "Maps")
                self.assertEqual(self.f.callback(action)["stdout"], "response=close")
                self.assertTrue(self.f.host("inspect")["denyRemoval"])
                self.f.host("clock", 301, 301, 300)
                self.assertEqual(self.f.callback(action)["stdout"], "response=close")
                self.assert_no_store(self.f.host("inspect"))

    def test_rule_limit_and_legacy_terminal_callback(self):
        for count in range(1, 9):
            result = self.f.host("arm", 960, "Maps", str(count))
            self.assertEqual(result["registered"], 2 * count)
            self.assertFalse(result["ready"])
        result = self.f.host("arm", 300, "Maps")
        self.assertIn("error", result)
        self.assertEqual(result["storedCount"], 8)
        self.assertEqual(result["allow"], ["Maps"])
        self.assertTrue(result["denyRemoval"])
        ledger = self.data / "sessions-v1.json"
        state = json.loads(ledger.read_text())
        for entry in state["sessions"]:
            entry.pop("recoverySchedule")
        ledger.write_text(json.dumps(state))
        self.f.callback("primary-end")
        after = self.f.host("inspect")
        self.assertEqual(after["storedCount"], 7)
        self.assertTrue(after["denyRemoval"])
        self.assertTrue(any("early terminal" in x for x in after["events"]))

    def test_confirmed_interruption_during_pending_registration(self):
        self.f.env["ZEN_REVIEW_PAUSE"] = "primary"
        with self.f.alive("arm", 300, "Maps") as (running, text):
            self.assertEqual(text.strip(), "REGISTERED")
            # The second start must refuse a pending rule, not queue another.
            self.f.env.pop("ZEN_REVIEW_PAUSE")
            attempt = self.f.host("arm", 300, "Maps")
            self.assertIn("error", attempt)
            self.assertFalse(attempt["ready"])
            self.assertEqual(attempt["pending"], 1)
            self.assert_no_store(self.f.host("enter", auth="denied"))
            output, errors = running.communicate(input="proceed\n", timeout=10)
            self.assertEqual(running.returncode, 0, errors)
            self.assertIn("error", json.loads(output))
        after = self.f.host("inspect")
        self.assert_no_store(after)
        self.assertEqual(after["registered"], 0)
        self.assertEqual(after["pending"], 0)


if __name__ == "__main__":
    unittest.main()
