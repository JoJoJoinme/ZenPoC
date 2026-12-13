"""Keep the public handoff, signed product identifiers and store metadata in sync."""
from copy import deepcopy
from pathlib import Path
import plistlib
import re
import unittest
from xml.etree import ElementTree

import testflight as package
from ci_simulator import validate_windows


ROOT = Path(__file__).resolve().parents[1]


class SubmissionChecks(unittest.TestCase):
    def test_private_controls_not_in_distribution_project(self):
        project = (ROOT / "ZenPoC.xcodeproj/project.pbxproj").read_text()
        for extra in ("validation/host", "validation/apple", "AuditIO", "ProbeApp.swift", "ZenConsentUITests",
                      "ZEN_LAB", "ModelProbe.swift", "Replay.swift", "LabPermission", "StorageProbe.swift", "CalendarProbe.swift",
                      "TimerProbe.swift", "ReadbackProbe.swift", "RemovalProbe.swift", "RemovalTests.swift",
                      "DiscardTests.swift", "SampleApp.swift", "DeadlineProbe.swift",
                      "TimerMonitor.swift", "FlowTests.swift", "PickerFixture.swift"):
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

    def test_simulator_evidence(self):
        observations = {"pid": 5, "trials": []}
        for duration in (300, 960, 1800, 3600, 5400, 7200):
            start = 10000.25
            end = 10001 + duration
            windows = []
            for kind, a, b in (("primary", min(start, end - 960), end),
                               ("recovery", end + 45, end + 1005)):
                windows.append({"kind": kind, "startUTCSeconds": a, "endUTCSeconds": b,
                                "returnedStartUTCSeconds": int(a), "returnedEndUTCSeconds": b,
                                "matches": True, "warningSeconds": 30})
            observations["trials"].append({"clickUTCSeconds": start, "durationSeconds": duration,
                                            "deadlineUTCSeconds": end, "windows": windows})
        validate_windows(observations, 5)
        for scenario in ("pid", "duration", "backup", "duplicate", "clock", "unexpected", "warning", "lateBackup"):
            broken = deepcopy(observations)
            first = broken["trials"][0]
            if scenario == "pid":
                broken["pid"] += 1
            elif scenario == "duration":
                broken["trials"].pop()
            elif scenario == "backup":
                first["windows"].pop()
            elif scenario == "duplicate":
                first["windows"][1]["kind"] = "primary"
            elif scenario == "clock":
                first["deadlineUTCSeconds"] += 60
            elif scenario == "warning":
                del first["windows"][1]["warningSeconds"]
            elif scenario == "lateBackup":
                for key in ("startUTCSeconds", "endUTCSeconds", "returnedStartUTCSeconds", "returnedEndUTCSeconds"):
                    first["windows"][1][key] += 15
            else:
                first["windows"][0]["returnedEndUTCSeconds"] -= 2
            with self.subTest(scenario=scenario), self.assertRaises(ValueError):
                validate_windows(broken, 5)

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
