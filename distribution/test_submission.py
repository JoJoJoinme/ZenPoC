"""Keep the public handoff, signed product identifiers and store metadata in sync."""
from pathlib import Path
import plistlib
import re
import unittest
from xml.etree import ElementTree

import testflight as package


ROOT = Path(__file__).resolve().parents[1]


class SubmissionChecks(unittest.TestCase):
    def test_private_controls_not_in_distribution_project(self):
        project = (ROOT / "ZenPoC.xcodeproj/project.pbxproj").read_text()
        for extra in ("validation/host", "AuditIO", "ProbeApp.swift", "ZenConsentUITests"):
            self.assertNotIn(extra, project)
        for scheme, config in package.CHANNELS.values():
            source = ROOT / "ZenPoC.xcodeproj/xcshareddata/xcschemes" / f"{scheme}.xcscheme"
            root = ElementTree.parse(source).getroot()
            self.assertFalse(root.findall(".//PreActions"))
            self.assertFalse(root.findall(".//PostActions"))
            self.assertEqual(root.find("ArchiveAction").get("buildConfiguration"), config)
        self.assertIn('SWIFT_ACTIVE_COMPILATION_CONDITIONS = "$(inherited) ZEN_ACCEPTANCE"', project)

    def test_app_group_and_distribution_request(self):
        identifiers = (ROOT / "Config/Signing.xcconfig").read_text()
        bundle = re.search(r"^ZEN_BUNDLE_ID\s*=\s*(\S+)", identifiers, re.MULTILINE)[1]
        group = re.search(r"^ZEN_APP_GROUP\s*=\s*(\S+)", identifiers, re.MULTILINE)[1]
        group = group.replace("$(ZEN_BUNDLE_ID)", bundle)
        for filename in ("family-controls-request.txt", "iphone.md"):
            text = (ROOT / "distribution" / filename).read_text()
            self.assertIn(group, text)
            for suffix in ("", ".monitor", ".shield", ".action"):
                self.assertIn(bundle + suffix, text)
        info = plistlib.loads((ROOT / "Config/ZenApp-Info.plist").read_bytes())
        self.assertEqual(info["ZenBuildConfiguration"], "$(CONFIGURATION)")
        self.assertIs(info["ITSAppUsesNonExemptEncryption"], False)

    def test_privacy_and_support_documents_are_reachable_from_app(self):
        app = (ROOT / "App/ZenApp.swift").read_text()
        submission = (ROOT / "distribution/app-store.md").read_text()
        for filename in ("SUPPORT.md", "PRIVACY.md"):
            self.assertTrue((ROOT / filename).is_file())
            link = "https://github.com/JoJoJoinme/ZenPoC/blob/master/" + filename
            self.assertIn(link, submission)
            self.assertIn(link, app)
        self.assertIn("issues/new", (ROOT / "SUPPORT.md").read_text())

    def test_metadata_limits(self):
        text = (ROOT / "distribution/app-store.md").read_text()

        def field(name):
            return re.search(r"^\| " + name + r" \| (.*?) \|$", text, re.MULTILINE)[1]

        self.assertLessEqual(len(field("名称")), 30)
        self.assertLessEqual(len(field("副标题")), 30)
        self.assertLessEqual(len(field("关键词").encode("utf-8")), 100)
        notes = text.split("## App Review 备注\n")[1].split("\n## ")[0].strip()
        self.assertLessEqual(len(notes.encode("utf-8")), 4000)
        self.assertLessEqual(len(text.split("### 描述\n")[1].split("\n## ")[0].strip()), 4000)
        self.assertLessEqual(len(text.split("### 宣传文本\n")[1].split("\n### ")[0].strip()), 170)
        self.assertNotIn("Zen PoC", text)


if __name__ == "__main__":
    unittest.main()
