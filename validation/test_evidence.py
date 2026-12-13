"""Make sure changing a recorded failure into an apparent success breaks verification."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import verify_results as audit
from verify_combined import inspect as check_clock_pair
from verify_guest import read, verify_reboots
from verify_timing import verify


class EvidenceTests(unittest.TestCase):
    def test_no_signing_or_upload(self):
        flight = audit.data(audit.APPLE / "preflight.json")
        audit.check_preflight(flight)
        for flag in ("appStoreConnectUpload", "appleDistributionCodeSigning"):
            with self.subTest(flag=flag), self.assertRaises(AssertionError):
                audit.check_preflight(dict(flight, **{flag: True}))
        flight["jobs"][1]["conclusion"] = "success"
        with self.assertRaises(AssertionError):
            audit.check_preflight(flight)

    def test_preserve_failing_apple_runs(self):
        index = audit.data(audit.APPLE / "index.json")
        audit.check_apple(index)
        for claim in ("physicaliPhone", "signedForDistribution", "submittedToApple"):
            with self.subTest(claim=claim), self.assertRaises(AssertionError):
                audit.check_apple(dict(index, **{claim: True}))
        old = deepcopy(index)
        del old["runs"]["permission-minimal"]
        with self.assertRaises(AssertionError):
            audit.check_apple(old)
        index["runs"]["incomplete-ended-27.2"]["conclusion"] = "success"
        with self.assertRaises(AssertionError):
            audit.check_apple(index)

    def test_do_not_substitute_ready_observer_for_delayed_trial(self):
        index = audit.data(audit.APPLE / "index.json")
        name = "expiry-backup-27.2"
        audit.check_monitor_store(index, name)
        index["runs"][name]["injectedMonitorCleanupSeconds"] = (
            index["runs"]["expiry-ready-27.2"]["injectedMonitorCleanupSeconds"]
        )
        with self.assertRaises(AssertionError):
            audit.check_monitor_store(index, name)

    def test_not_delivered_is_not_an_automatic_unlock(self):
        source = audit.HOST / "timing/release-strict-5.json"
        self.assertEqual(len(list(verify(source, "release", "strict", 5))), 7)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "copy.json"
            for diff in ({"phase": "UNLOCKED"}, {"relativeToOriginalEnd": 59}, {"shield": "none"}):
                payload = audit.data(source)
                row = next(r for r in payload["observations"] if r["step"] == "no_delivery")
                row.update(diff)
                target.write_text(json.dumps(payload))
                with self.subTest(edit=diff), self.assertRaises(AssertionError):
                    list(verify(target, "release", "strict", 5))

    def test_file_lock_timeouts_are_not_successes(self):
        payload = audit.data(audit.HOST / "suspension.json")
        audit.suspension_table(payload)
        case = next(r for r in payload["cases"] if r["condition"] == "until65")
        event = next(s for s in case["steps"] if s["action"] == "backup-start")
        event["callbackError"] = ""
        with self.assertRaises(AssertionError):
            audit.suspension_table(payload)

    def test_new_kernel_and_durable_session_required(self):
        events, _ = read(audit.HOST / "guest/reboot-30.json")
        self.assertEqual(len(list(verify_reboots(events, 30))), 8)
        copy = deepcopy(events)
        boots = [e for e in copy if e["action"] == "boot"]
        boots[1]["guestBoot"] = boots[0]["guestBoot"]
        with self.assertRaises(AssertionError):
            list(verify_reboots(copy, 30))
        next(e for e in events if e["action"] == "witness")["sha256"] = "0" * 64
        with self.assertRaises(AssertionError):
            list(verify_reboots(events, 30))

    def test_clock_rollback_requires_outside_time_and_manual_recovery(self):
        payload = audit.data(audit.HOST / "guest/rollback-90-restart.json")
        binaries = audit.data(audit.HOST / "guest/clock.json")["binaries"]
        self.assertEqual(len(list(check_clock_pair(payload, 90, True, binaries))), 3)
        for edit in ({"offset": 60}, {"phase": "UNLOCKED"}):
            case = deepcopy(payload)
            event = next(e for e in case["events"] if e.get("stage") == "after-63")
            event.update(edit)
            with self.subTest(edit=edit), self.assertRaises(AssertionError):
                list(check_clock_pair(case, 90, True, binaries))

    def test_first_minute_misses_do_not_disappear_from_late_results(self):
        payload = audit.data(audit.HOST / "late.json")
        audit.late_table(payload)
        for edit in ({"phase": "UNLOCKED"}, {"relative": 59}, {"ledgerSHA256": "0" * 64}):
            case = deepcopy(payload)
            event = next(e for e in case["observations"][0]["steps"] if e["step"] == "oneMinute")
            event.update(edit)
            with self.subTest(edit=edit), self.assertRaises(AssertionError):
                audit.late_table(case)


if __name__ == "__main__":
    unittest.main()
