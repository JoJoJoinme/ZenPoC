"""Check public Apple schema metadata only. No MDM, profiles, device operations, or installation."""
import argparse
from hashlib import sha1, sha256
import json
from pathlib import Path
import yaml

REVISION = "9e7fdbe23990b2551c4b29b39bc8b0de956805eb"
BLOBS = {
    "mdm/profiles/TopLevel.yaml": "088579f77784071b51c0641d9b563a6a71c1f525",
    "mdm/profiles/com.apple.applicationaccess.yaml": "c503cae4e54bfefc3b81dce33d7d9770efcf8760",
    "declarative/declarations/configurations/app.settings.yaml": "0f6991f8f363069fc763482b2298217ce1b61973",
}


def keys(rows):
    table = {item["key"]: item for item in rows}
    assert len(table) == len(rows)
    return table


def evaluate(root):
    meta, tables = {}, []
    for path, blob in BLOBS.items():
        raw = (root / path).read_bytes()
        assert sha1(b"blob %d\0" % len(raw) + raw).hexdigest() == blob, path
        meta[path] = {"gitBlob": blob, "sha256": sha256(raw).hexdigest(),
                      "url": f"https://github.com/apple/device-management/blob/{REVISION}/{path}"}
        tables.append(yaml.safe_load(raw))
    top, restrictions, declarative = tables
    general = keys(top["payloadkeys"])
    assert general["DurationUntilRemoval"]["type"] == "<real>"
    assert general["RemovalDate"]["type"] == "<date>"
    assert all(general[k]["presence"] == "optional" for k in ("RemovalDate", "DurationUntilRemoval"))
    assert "automatically removes" in general["RemovalDate"]["content"]
    assert "earliest date" in general["DurationUntilRemoval"]["content"]
    assert "update button" in general["PayloadExpirationDate"]["content"]
    old = keys(restrictions["payloadkeys"])
    supervised = ["allowAppRemoval", "allowEnablingRestrictions", "forceAutomaticDateAndTime", "allowListedAppBundleIDs"]
    for name in supervised:
        ios = old[name]["supportedOS"]["iOS"]
        assert ios["supervised"] and ios["userenrollment"]["mode"] == "forbidden", name
    assert "disables ScreenTime if already enabled" in old["allowEnablingRestrictions"]["content"]
    assert old["allowListedAppBundleIDs"]["supportedOS"]["iOS"]["deprecated"] == "27.0"
    policy = declarative["payload"]
    ios = policy["supportedOS"]["iOS"]
    assert policy["declarationtype"] == "com.apple.configuration.app.settings"
    assert ios["introduced"] == "27.0" and ios["allowed-enrollments"] == ["supervised"]
    allowed = keys(keys(declarative["payloadkeys"])["Allowed"]["subkeys"])
    assert allowed["AllowedApps"]["combinetype"] == "set-intersection"
    assert allowed["DeniedApps"]["combinetype"] == "set-union"
    return {
        "schemaOnly": True, "installedProfileCount": 0, "physicalDevice": False,
        "automaticRemovalObserved": False, "sources": meta,
        "profileMetadata": {"seconds": "DurationUntilRemoval", "date": "RemovalDate",
                            "both": "earliest", "PayloadExpirationDate": "update prompt"},
        "supervisedRestrictionsNotUserEnrollment": supervised,
        "screenTimeDisableRisk": "allowEnablingRestrictions",
        "iOS27Deprecated": "allowListedAppBundleIDs",
        "declarativeAppSettings": {"requiresSupervision": True,
                                   "allowed": "intersection", "denied": "union"},
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apple_sources", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.write_text(json.dumps(evaluate(args.apple_sources), indent=2) + "\n")
    print("Checked 3 Apple schemas. No device or management service contacted.")
