"""Negative packaging checks with local files, no Apple account or upload."""
import csv
from hashlib import sha256
from pathlib import Path
import plistlib
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

import testflight as release
import check


class ExportFixtureTests(unittest.TestCase):
    """Exercise the exported-bundle checks without representing these fixtures as real signatures."""
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = self.root / "unpacked/Payload/ZenApp.app"
        self.app.mkdir(parents=True)
        self.team = "LABTEAM000"
        self.group = "group.dev.zen.lab"
        self.expected = {"CFBundleIdentifier": "dev.zen.lab", "ZenAppGroup": self.group,
                         "CFBundleVersion": "11.1", "CFBundleShortVersionString": "1.0"}
        self.channel("release")
        icon = release.PROJECT / "App/Assets.xcassets/AppIcon.appiconset/Zen.png"
        shutil.copyfile(icon, self.app / "AppIcon60x60.png")
        suffix = {"ZenMonitor": ".monitor", "ZenShield": ".shield", "ZenShieldAction": ".action"}
        for name, point in check.EXTENSIONS.items():
            plugin = self.app / "PlugIns" / (name + ".appex")
            plugin.mkdir(parents=True)
            data = {**self.expected, "NSExtension": {"NSExtensionPointIdentifier": point},
                    "CFBundleIdentifier": self.expected["CFBundleIdentifier"] + suffix[name]}
            if name == "ZenShield":
                data.pop("ZenAppGroup")
            (plugin / "Info.plist").write_bytes(plistlib.dumps(data))
        self.components = release.component_bundles(self.app)
        for item in self.components:
            if item.stem != "ZenShield":
                shutil.copyfile(release.PROJECT / "Config/PrivacyInfo.xcprivacy", item / "PrivacyInfo.xcprivacy")
            marker = plistlib.dumps({"DeveloperCertificates": [item.name.encode()]})
            (item / "embedded.mobileprovision").write_bytes(marker)

    def channel(self, channel):
        info = {**self.expected, "ZenBuildConfiguration": release.CHANNELS[channel][1],
                "CFBundleDisplayName": "Zen 专注", "ITSAppUsesNonExemptEncryption": False,
                "CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "AppIcon",
                                 "CFBundleIconFiles": ["AppIcon60x60"]}}}
        (self.app / "Info.plist").write_bytes(plistlib.dumps(info))

    def verify(self, channel="release", mismatch=None, absent=None):
        def run(cmd, **options):
            if cmd[0] == "ditto":
                return
            self.assertEqual(cmd[:3], ["codesign", "-d", "--extract-certificates"])
            name = Path(cmd[-1]).name
            if name != absent:
                record = b"other-bundle" if mismatch == name else name.encode()
                (Path(options["cwd"]) / "codesign0").write_bytes(record)

        def profile(cmd):
            self.assertEqual(cmd[:4], ["security", "cms", "-D", "-i"])
            return Path(cmd[-1]).read_bytes()

        with patch.object(check, "signed_permissions") as signatures, \
             patch.object(release.subprocess, "run", side_effect=run), \
             patch.object(release.subprocess, "check_output", side_effect=profile), \
             patch("builtins.print"):
            release.verify_export(self.root / "model.ipa", self.root, self.expected, self.team, channel)
        return signatures.call_args_list

    def test_both_channels_require_all_four_roles_and_exact_group_users(self):
        for channel in ("internal", "release"):
            self.channel(channel)
            calls = self.verify(channel)
            self.assertEqual(len(calls), 4)
            self.assertEqual({c.args[0].stem: c.args[1] for c in calls},
                             {"ZenApp": self.group, "ZenMonitor": self.group,
                              "ZenShield": None, "ZenShieldAction": self.group})
            self.assertTrue(all(c.kwargs == {"team": self.team, "distribution": True} for c in calls))

    def test_missing_or_mismatched_leaf_fails_for_every_role(self):
        for item in self.components:
            for reason in ("absent", "mismatch"):
                with self.subTest(item=item.name, reason=reason), self.assertRaisesRegex(ValueError, "签名证书"):
                    self.verify(**{reason: item.name})

    def test_rejects_wrong_extension_id_entry_build_or_group(self):
        for item in self.components[:-1]:
            info = item / "Info.plist"
            original = info.read_bytes()
            fields = {"CFBundleIdentifier": "dev.other", "CFBundleVersion": "2.0", "CFBundleShortVersionString": "0.8",
                      "NSExtension": {"NSExtensionPointIdentifier": "wrong.service"}}
            if item.stem != "ZenShield":
                fields["ZenAppGroup"] = "group.other"
            for key, value in fields.items():
                with self.subTest(item=item.name, key=key), self.assertRaises(ValueError):
                    info.write_bytes(plistlib.dumps({**plistlib.loads(original), key: value}))
                    self.verify()
                info.write_bytes(original)

    def test_missing_clock_privacy_reason_rejected(self):
        for item in self.components:
            if item.stem == "ZenShield":
                continue
            privacy = item / "PrivacyInfo.xcprivacy"
            original = privacy.read_bytes()
            with self.subTest(item=item.name), self.assertRaisesRegex(ValueError, "隐私声明"):
                privacy.write_bytes(plistlib.dumps({"NSPrivacyAccessedAPITypes": []}))
                self.verify()
            privacy.write_bytes(original)

    def test_rejects_wrong_channel_extra_bundle_and_undeclared_extension(self):
        with self.assertRaises(ValueError):
            self.verify("internal")
        extra = self.app.parent / "Second.app"
        extra.mkdir()
        with self.assertRaises(ValueError):
            self.verify()
        extra.rmdir()
        (self.app / "PlugIns/Other.appex").mkdir()
        with self.assertRaises(ValueError):
            self.verify()


class ReleaseImageChecks(unittest.TestCase):
    def test_store_files_match_six_verified_rgb_exports(self):
        root = release.PROJECT / "distribution/screenshots"
        with (root / "checksums.tsv").open() as table:
            entries = list(csv.DictReader(table, delimiter="\t"))
        expected = {(model + "/" + suffix): dimensions
                    for model, dimensions in (("iPhone-16-Pro", (1206, 2622)), ("iPhone-16-Pro-Max", (1320, 2868)))
                    for suffix in ("01-Focus.png", "02-Setup.png", "03-Instructions.png")}
        self.assertEqual(set(expected), {row["path"] for row in entries})
        self.assertEqual(len(entries), len(expected))
        for row in entries:
            blob = (root / row["path"]).read_bytes()
            self.assertEqual(blob[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(blob[12:16], b"IHDR")
            width, height, depth, pixel_format = struct.unpack(">IIBB", blob[16:26])
            self.assertEqual((width, height), expected[row["path"]])
            self.assertEqual((depth, pixel_format), (8, 2))
            self.assertEqual(row["size"], f"{width}x{height}")
            self.assertEqual(sha256(blob).hexdigest(), row["packagedFileSHA256"])
