from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

import testflight as beta


class TestFlightChecks(unittest.TestCase):
    def test_permissions_match_all_extension_roles(self):
        group = "group.io.github.jojojoinme.zenpoc"
        for target in ("ZenApp", "ZenMonitor", "ZenShieldAction"):
            self.assertEqual(beta.requested_entitlements(target, group),
                             {beta.FAMILY: True, beta.APP_GROUP: [group]})
        self.assertEqual(beta.requested_entitlements("ZenShield", group), {beta.FAMILY: True})
        self.assertTrue(beta.export_options("TEAM123456")["testFlightInternalTestingOnly"])

    def test_upload_requires_credentials(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(beta.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "ASC_PRIVATE_KEY"):
                beta.publish(Path("missing-archive"))
            run.assert_not_called()

    def test_only_the_verified_ipa_can_be_uploaded(self):
        credentials = ("TEAM123456", "KEY1234567", "11111111-1111-1111-1111-111111111111", "test-only")
        for invalid in (True, False):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as d:
                work = Path(d)
                app = beta.app_in(beta.archive_path(work))
                app.mkdir(parents=True)
                (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleVersion": "2.1"}))
                events = []
                def command(cmd, **kwargs):
                    if "-exportArchive" in cmd:
                        out = Path(cmd[cmd.index("-exportPath") + 1])
                        out.mkdir()
                        (out / "Zen.ipa").write_bytes(b"fixture")
                    if "--upload-app" in cmd:
                        events.append(("upload", cmd[cmd.index("-f") + 1]))
                def verify(ipa, *args):
                    events.append(("verify", str(ipa)))
                    if invalid:
                        raise ValueError("missing entitlement")
                with patch.object(beta, "apple_credentials", return_value=credentials), \
                     patch.object(beta.subprocess, "run", side_effect=command), \
                     patch.object(beta, "verify_export", side_effect=verify):
                    if invalid:
                        with self.assertRaisesRegex(ValueError, "missing entitlement"):
                            beta.publish(work)
                        self.assertEqual([e[0] for e in events], ["verify"])
                    else:
                        with redirect_stdout(StringIO()):
                            beta.publish(work)
                        self.assertEqual(events, [("verify", events[0][1]), ("upload", events[0][1])])


if __name__ == "__main__":
    unittest.main()
