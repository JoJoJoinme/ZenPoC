from contextlib import redirect_stdout
from itertools import product
from datetime import datetime, timedelta
from xml.etree import ElementTree
from io import StringIO
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

import testflight as beta
from check import validate_permissions


class TestFlightChecks(unittest.TestCase):
    def test_permissions_match_all_extension_roles(self):
        group = "group.io.github.jojojoinme.zenpoc"
        for target in ("ZenApp", "ZenMonitor", "ZenShieldAction"):
            self.assertEqual(beta.requested_entitlements(target, group),
                             {beta.FAMILY: True, beta.APP_GROUP: [group]})
        self.assertEqual(beta.requested_entitlements("ZenShield", group), {beta.FAMILY: True})
        self.assertTrue(beta.export_options("TEAM123456")["testFlightInternalTestingOnly"])

    def test_release_is_not_internal_only(self):
        self.assertFalse(beta.export_options("TEAM123456", "release")["testFlightInternalTestingOnly"])
        for channel, (scheme, config) in beta.CHANNELS.items():
            source = beta.PROJECT / "ZenPoC.xcodeproj/xcshareddata/xcschemes" / f"{scheme}.xcscheme"
            archive = ElementTree.parse(source).find("ArchiveAction")
            self.assertEqual(archive.get("buildConfiguration"), config)
            self.assertEqual(beta.archive_path(Path("work"), channel).stem, scheme)
        with self.assertRaises(ValueError):
            beta.export_options("TEAM123456", "typo")

    def test_invalid_version_never_starts_xcode(self):
        for value in ("0", "1.100", "a", "12; command", "01.1", "2.3.4.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                beta.prepare(Path("missing-archive"), value)

    def test_rejects_internal_archive_on_release_channel(self):
        for scheme, configuration in (("ZenAcceptance", "Release"), ("ZenApp", "Acceptance")):
            with tempfile.TemporaryDirectory() as d, patch.object(beta, "apple_credentials", return_value=("", "", "", "")):
                work = Path(d)
                archive = beta.archive_path(work, "release")
                app = beta.app_in(archive)
                app.mkdir(parents=True)
                (archive / "Info.plist").write_bytes(plistlib.dumps({"SchemeName": scheme}))
                (app / "Info.plist").write_bytes(plistlib.dumps({"ZenBuildConfiguration": configuration}))
                with patch.object(beta.subprocess, "run") as run, self.assertRaisesRegex(ValueError, "不匹配"):
                    beta.publish(work, "release")
                run.assert_not_called()

    def test_distribution_requires_matching_valid_profile(self):
        group = "group.test"
        team = "TEAM123456"
        app = "test.id"
        signature = {
            beta.FAMILY: True, beta.APP_GROUP: [group], "application-identifier": team+"."+app,
            "com.apple.developer.team-identifier": team,
        }
        valid = {"TeamIdentifier": [team], "ApplicationIdentifierPrefix": [team],
                 "Entitlements": {**signature, "beta-reports-active": True},
                 "ExpirationDate": datetime.now() + timedelta(days=30)}
        validate_permissions(signature, valid, app, group, team=team, distribution=True)
        for change in ({"TeamIdentifier": ["OTHER"]}, {"ProvisionedDevices": []},
                       {"ProvisionsAllDevices": True}, {"ExpirationDate": datetime(2020, 1, 1)},
                       {"Entitlements": signature}, {"Entitlements": {**valid["Entitlements"], beta.FAMILY: False}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_permissions(signature, {**valid, **change}, app, group, team=team, distribution=True)
        for change in ({beta.FAMILY: False}, {beta.APP_GROUP: []}, {"get-task-allow": True},
                       {"application-identifier": team+".other"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_permissions({**signature, **change}, valid, app, group, team=team, distribution=True)

    def test_summary_is_optional_and_does_not_echo_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "summary.md"
            with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(output),
                                         "ASC_PRIVATE_KEY": "never-in-a-summary"}, clear=True):
                beta.workflow_note("归档通过")
                self.assertEqual(output.read_text().strip(), "归档通过")
        with patch.dict(os.environ, {}, clear=True):
            beta.workflow_note("无 GitHub 环境")

    def test_upload_requires_credentials(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(beta.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "ASC_PRIVATE_KEY"):
                beta.publish(Path("missing-archive"))
            run.assert_not_called()

    def test_only_the_verified_ipa_can_be_uploaded(self):
        credentials = ("TEAM123456", "KEY1234567", "11111111-1111-1111-1111-111111111111", "test-only")
        for channel, invalid in product(beta.CHANNELS, (True, False)):
            with self.subTest(invalid=invalid, channel=channel), tempfile.TemporaryDirectory() as d:
                work = Path(d)
                archive = beta.archive_path(work, channel)
                scheme, configuration = beta.build_target(channel)
                app = beta.app_in(archive)
                app.mkdir(parents=True)
                (archive / "Info.plist").write_bytes(plistlib.dumps({"SchemeName": scheme}))
                (app / "Info.plist").write_bytes(plistlib.dumps({
                    "CFBundleVersion": "2.1", "ZenBuildConfiguration": configuration,
                    "CFBundleDisplayName": "Zen 专注", "ITSAppUsesNonExemptEncryption": False,
                }))
                events = []
                def command(cmd, **kwargs):
                    if "-exportArchive" in cmd:
                        options = plistlib.loads(Path(cmd[cmd.index("-exportOptionsPlist") + 1]).read_bytes())
                        self.assertEqual(options["testFlightInternalTestingOnly"], channel == "internal")
                        out = Path(cmd[cmd.index("-exportPath") + 1])
                        out.mkdir()
                        (out / "Zen.ipa").write_bytes(b"fixture")
                    if "--upload-app" in cmd:
                        events.append(("upload", cmd[cmd.index("-f") + 1]))
                def verify(ipa, *args):
                    events.append(("verify", str(ipa)))
                    if invalid:
                        raise ValueError("missing entitlement")
                with patch.object(beta, "workflow_note") as note, \
                     patch.object(beta, "apple_credentials", return_value=credentials), \
                     patch.object(beta.subprocess, "run", side_effect=command), \
                     patch.object(beta, "verify_export", side_effect=verify):
                    if invalid:
                        with self.assertRaisesRegex(ValueError, "missing entitlement"):
                            beta.publish(work, channel)
                        self.assertEqual([e[0] for e in events], ["verify"])
                        note.assert_not_called()
                    else:
                        with redirect_stdout(StringIO()):
                            beta.publish(work, channel)
                        self.assertEqual(events, [("verify", events[0][1]), ("upload", events[0][1])])
                        note.assert_called_once()
                        self.assertIn("正式候选版" if channel == "release" else "仅限内部", note.call_args[0][0])
                        self.assertNotIn(credentials[-1], note.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
