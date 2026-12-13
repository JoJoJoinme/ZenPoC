"""Add a simulator-only UI target to the probe's temporary Xcode project."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
TARGET = "C00100000000000000000001"
APP = "C826995382CD698C532B67F1"
SCHEME = "ZenConsent"


def prepare(project, *, interface=None):
    project = Path(project).resolve()
    if interface not in (None, "internal", "release"):
        raise ValueError("Unknown simulator UI test channel")
    root = HERE.parents[3]
    source = root / "App/ZenApp.swift" if interface else HERE.parent / "ProbeApp.swift"
    if project == root or (project / "App/ZenApp.swift").read_bytes() != source.read_bytes():
        raise ValueError("UI tests require a separate copy of the selected simulator app")
    tests = HERE.parents[1] / "interface/ZenInterfaceTests.swift" if interface else HERE / "ZenConsentUITests.swift"
    fragment = (HERE / "Target.pbxfragment").read_text()
    if interface == "release":
        fragment = fragment.replace("Acceptance", "Release").replace(
            "GENERATE_INFOPLIST_FILE = YES;", 'SWIFT_ACTIVE_COMPILATION_CONDITIONS = "ZEN_UI_RELEASE"; GENERATE_INFOPLIST_FILE = YES;')
    package = project / "ZenPoC.xcodeproj"
    pbx = package / "project.pbxproj"
    data = pbx.read_text()
    edits = {
        "\n/* Begin PBXBuildFile section */": fragment + "\n",
        "\t\t\ttargets = (\n": "\t\t\t\t" + TARGET + ",\n",
        "\t\t\tattributes = {\n": "\t\t\t\tTargetAttributes = { " + TARGET + " = { TestTargetID = " + APP + "; }; };\n",
        "/* group Products */ = {\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n": "\t\t\t\tC00100000000000000000002,\n",
        "/* group root */ = {\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n": "\t\t\t\tC00100000000000000000005,\n",
    }
    for marker, addition in edits.items():
        if data.count(marker) != 1:
            raise ValueError(f"Unexpected Xcode project layout at {marker!r}")
        data = data.replace(marker, marker + "\n" + addition)
    pbx.write_text(data)
    shutil.copyfile(tests, project / "ZenConsentUITests.swift")
    schemes = package / "xcshareddata/xcschemes"
    scheme = ET.parse(schemes / "ZenAcceptance.xcscheme")
    entries = scheme.find("BuildAction/BuildActionEntries")
    test = scheme.find("TestAction")
    if entries is None or test is None:
        raise ValueError("ZenAcceptance scheme lacks build/test actions")
    if interface == "release":
        test.set("buildConfiguration", "Release")
    entry = ET.SubElement(entries, "BuildActionEntry", buildForTesting="YES", buildForRunning="NO",
                          buildForProfiling="NO", buildForArchiving="NO", buildForAnalyzing="NO")
    testables = ET.SubElement(test, "Testables")
    ref = ET.SubElement(testables, "TestableReference", skipped="NO", parallelizable="NO")
    for parent in (entry, ref):
        ET.SubElement(parent, "BuildableReference", BuildableIdentifier="primary",
                      BlueprintIdentifier=TARGET, BlueprintName="ZenConsentUITests",
                      BuildableName="ZenConsentUITests.xctest", ReferencedContainer="container:ZenPoC.xcodeproj")
    scheme.write(schemes / (SCHEME + ".xcscheme"), encoding="utf-8", xml_declaration=True)
    return SCHEME


def start(derived, device, out, request_passcode=False, minimal=False):
    method = "testRequestDeviceAuthentication" if request_passcode else "testVisibleConsent"
    if minimal:
        method = "testMinimalRequest"
    products = Path(derived) / "Build/Products"
    plans = sorted(products.glob("*.xctestrun"))
    if len(plans) != 1:
        raise RuntimeError(f"Expected one built UI test plan in {products}, got {plans}")
    cmd = ["xcodebuild", "-xctestrun", str(plans[0]), "-destination", f"id={device}",
           "-destination-timeout", "40", "-resultBundlePath", str(Path(out) / "consent.xcresult"),
           "-parallel-testing-enabled", "NO", f"-only-testing:ZenConsentUITests/ScreenTimeConsentTests/{method}",
           "test-without-building"]
    stream = Path(out) / "consent-result-stream.jsonl"
    stream.touch(exist_ok=False)
    cmd[1:1] = ["-resultStreamPath", str(stream)]
    with (Path(out) / "consent-xctest.log").open("w") as log:
        return subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env={**os.environ, "NSUnbufferedIO": "YES"}, start_new_session=True)


def collect(out, timeout=15):
    out = Path(out)
    bundle = out / "consent.xcresult"
    result = {"bundlePresent": bundle.is_dir()}
    until = time.monotonic() + timeout
    if bundle.is_dir():
        for step, cmd in (
            ("summary", ["get", "test-results", "summary", "--path", str(bundle)]),
            ("attachments", ["export", "attachments", "--path", str(bundle),
                             "--output-path", str(out / "consent-attachments")]),
        ):
            try:
                info = subprocess.run(["xcrun", "xcresulttool", *cmd], text=True, capture_output=True,
                                      timeout=max(1, until - time.monotonic()), check=True)
                result[step] = json.loads(info.stdout) if step == "summary" else "exported"
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                result[step] = {"diagnostic": str(error)}
    (out / "consent-xctest.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return result
