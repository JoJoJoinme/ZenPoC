"""Archive an unsigned Acceptance or Release build with the selected Xcode, or run it on iOS 27.

From the project root on an Apple silicon Mac with Xcode 27 selected:
  python3 validation/apple/check.py sdk --channel release
  python3 validation/apple/check.py sdk --require-sdk-major 27 --report /tmp/zen-preflight.json
  python3 validation/apple/check.py sim --launch
  python3 validation/apple/check.py device --udid DEVICE_UDID --launch

Configure the team's existing development profiles in Config/Signing.xcconfig
before the signed device build. --launch opts in to installing the built app
and opening its initial screen. Starting a Zen session is a separate action.
"""

import argparse
from datetime import datetime, timezone
import fnmatch
import json
import platform
import plistlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
APP_GROUP = "com.apple.security.application-groups"
FAMILY = "com.apple.developer.family-controls"
EXTENSIONS = {
    "ZenMonitor": "com.apple.deviceactivity.monitor-extension",
    "ZenShield": "com.apple.ManagedSettingsUI.shield-configuration-service",
    "ZenShieldAction": "com.apple.ManagedSettings.shield-action-service",
}


def capture(*cmd):
    return subprocess.check_output(cmd)


CHANNELS = {"internal": ("ZenAcceptance", "Acceptance"), "release": ("ZenApp", "Release")}


def build_target(channel):
    if channel not in CHANNELS:
        raise ValueError("未知发布渠道")
    return CHANNELS[channel]


def validate_configuration(info, channel):
    _, configuration = build_target(channel)
    if info.get("ZenBuildConfiguration") != configuration:
        raise ValueError(f"发布渠道与主程序配置不匹配，需要 {configuration}")
    if info.get("CFBundleDisplayName") != "Zen 专注":
        raise ValueError("应用显示名称不匹配")
    if info.get("ITSAppUsesNonExemptEncryption") is not False:
        raise ValueError("请核对当前版本的出口合规声明")


def simulator(udid, pro_max=False):
    devices = json.loads(capture("xcrun", "simctl", "list", "devices", "available", "--json"))
    matches = []
    for runtime, entries in devices["devices"].items():
        if not re.fullmatch(r"com\.apple\.CoreSimulator\.SimRuntime\.iOS-27(?:-\d+)*", runtime):
            continue
        for device in entries:
            model = "com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro" + ("-Max" if pro_max else "")
            if device.get("deviceTypeIdentifier") != model:
                continue
            if udid is None or device["udid"].lower() == udid.lower():
                matches.append((device["udid"], runtime))
    if len(matches) != 1:
        raise ValueError(f"找到 {len(matches)} 台匹配的模拟器。用 xcrun simctl list devices available 核对 iOS 27 和 iPhone 16 Pro，可用 --udid 指定一台。")
    return matches[0]


def physical(udid):
    devices = json.loads(capture("xcrun", "xcdevice", "list"))
    for item in devices:
        if item.get("identifier", "").lower() != udid.lower() or item.get("simulator", True):
            continue
        version = item.get("operatingSystemVersion", "")
        model = item.get("modelName")
        if not item.get("available") or not re.match(r"^27(?:\.|\s|$)", version):
            break
        if model != "iPhone 16 Pro" and item.get("modelCode") != "iPhone17,1":
            break
        return item["identifier"], version
    raise ValueError("指定 UDID 不是当前可用的 iPhone 16 Pro / iOS 27。用 xcrun xcdevice list 核对型号、系统 build 和配对状态。")


def validate_permissions(signature, profile, bundle_id, group, *, team=None, distribution=False):
    granted = profile["Entitlements"]
    if signature.get(FAMILY) is not True or granted.get(FAMILY) is not True:
        raise ValueError(f"{bundle_id} 的签名或描述文件缺少 Family Controls")
    if group and (group not in signature.get(APP_GROUP, []) or
                  not any(fnmatch.fnmatchcase(group, p) for p in granted.get(APP_GROUP, []))):
        raise ValueError(f"{bundle_id} 的签名或描述文件未包含共享 App Group")
    if team:
        if (team not in profile.get("TeamIdentifier", []) or
                any(ent.get("com.apple.developer.team-identifier") != team for ent in (signature, granted))):
            raise ValueError(f"{bundle_id} 的签名与描述文件未匹配选定团队")
        app_id = signature.get("application-identifier", "")
        if (not any(app_id == prefix + "." + bundle_id for prefix in profile.get("ApplicationIdentifierPrefix", []))
                or granted.get("application-identifier") != app_id):
            raise ValueError(f"{bundle_id} 的签名、显式 App ID 与描述文件不匹配")
    if distribution:
        expires = profile.get("ExpirationDate")
        if not isinstance(expires, datetime) or expires.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
            raise ValueError(f"{bundle_id} 的分发描述文件已过期或缺少到期日期")
        if ("ProvisionedDevices" in profile or profile.get("ProvisionsAllDevices") or
                signature.get("get-task-allow") or granted.get("get-task-allow") or
                granted.get("beta-reports-active") is not True):
            raise ValueError(f"{bundle_id} 需要支持 TestFlight 的 App Store 分发描述文件")


def signed_permissions(path, group, *, team=None, distribution=False):
    subprocess.run(["codesign", "--verify", "--strict", str(path)], check=True)
    signature = plistlib.loads(capture("codesign", "-d", "--entitlements", "-", "--xml", str(path)))
    profile = plistlib.loads(capture("security", "cms", "-D", "-i", str(path / "embedded.mobileprovision")))
    info = plistlib.loads((path / "Info.plist").read_bytes())
    validate_permissions(signature, profile, info["CFBundleIdentifier"], group,
                         team=team, distribution=distribution)


def check_app_icon(app, info):
    primary = info.get("CFBundleIcons", {}).get("CFBundlePrimaryIcon", {})
    if primary.get("CFBundleIconName") != "AppIcon":
        raise ValueError("编译产品缺少 AppIcon 主图标声明")
    names = primary.get("CFBundleIconFiles", [])
    for path in app.glob("*.png"):
        if any(isinstance(name, str) and name and path.stem.startswith(Path(name).stem) for name in names):
            with path.open("rb") as image:
                if image.read(8) == b"\x89PNG\r\n\x1a\n":
                    return
    catalog = app / "Assets.car"
    if catalog.is_file():
        entries = json.loads(capture("xcrun", "assetutil", "--info", str(catalog)))
        for entry in entries:
            if any(str(entry.get(key, "")).startswith("AppIcon") for key in ("Name", "RenditionName")):
                return
    raise ValueError("编译产品中找不到可识别的 AppIcon 资源")


def check_bundle(app, signed, *, expected_team=None, expected_group=None, expected_id=None,
                 expected_build=None, expected_version=None, distribution=False, channel=None):
    info = plistlib.loads((app / "Info.plist").read_bytes())
    if channel is not None:
        validate_configuration(info, channel)
    group = info["ZenAppGroup"]
    if not group or "$(" in group or (expected_group and group != expected_group):
        raise ValueError("App Group 未展开或与工程设置不匹配")
    bundle_id = info["CFBundleIdentifier"]
    if expected_id and bundle_id != expected_id:
        raise ValueError("主程序的 Bundle ID 与签名配置不匹配")
    plugins = app / "PlugIns"
    if {p.name for p in plugins.glob("*.appex")} != {name + ".appex" for name in EXTENSIONS}:
        raise ValueError("嵌入扩展清单不匹配")
    suffixes = {"ZenMonitor": ".monitor", "ZenShield": ".shield", "ZenShieldAction": ".action"}
    bundles = [(app, info, group)]
    for name, point in EXTENSIONS.items():
        plugin = plugins / (name + ".appex")
        data = plistlib.loads((plugin / "Info.plist").read_bytes())
        if data["NSExtension"]["NSExtensionPointIdentifier"] != point:
            raise ValueError(f"{name} 扩展入口不符")
        if data["CFBundleIdentifier"] != bundle_id + suffixes[name]:
            raise ValueError(f"{name} 的 Bundle ID 与主程序不匹配")
        uses_group = name in {"ZenMonitor", "ZenShieldAction"}
        if uses_group and group != data.get("ZenAppGroup"):
            raise ValueError(f"{name} 与主程序使用了不同的 App Group")
        bundles.append((plugin, data, group if uses_group else None))
    check_app_icon(app, info)
    for path, data, required_group in bundles:
        if path != app and (data.get("CFBundleVersion") != info.get("CFBundleVersion") or
                            data.get("CFBundleShortVersionString") != info.get("CFBundleShortVersionString")):
            raise ValueError(f"{path.name} 与主程序的版本不匹配")
        if required_group:
            manifest = plistlib.loads((path / "PrivacyInfo.xcprivacy").read_bytes())
            reasons = [item for item in manifest.get("NSPrivacyAccessedAPITypes", [])
                       if item.get("NSPrivacyAccessedAPIType") == "NSPrivacyAccessedAPICategorySystemBootTime"]
            if not any("35F9.1" in item.get("NSPrivacyAccessedAPITypeReasons", []) for item in reasons):
                raise ValueError(f"{path.name} 缺少连续时钟隐私声明")
        if expected_build and data.get("CFBundleVersion") != expected_build:
            raise ValueError(f"{path.name} 的构建号不匹配")
        if expected_version and data.get("CFBundleShortVersionString") != expected_version:
            raise ValueError(f"{path.name} 的版本号不匹配")
        if signed:
            signed_permissions(path, required_group, team=expected_team, distribution=distribution)
    return bundle_id


def sdk_details(name, required_major):
    version = capture("xcrun", "--sdk", name, "--show-sdk-version").decode().strip()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        raise ValueError(f"无法识别所选 SDK 版本 {version!r}")
    if required_major is not None and int(version.split(".")[0]) != required_major:
        raise ValueError(f"所选 Xcode 的 {name} SDK 版本为 {version}，本次要求 {required_major}.x")
    path = Path(capture("xcrun", "--sdk", name, "--show-sdk-path").decode().strip())
    if not any((path / filename).is_file() for filename in ("SDKSettings.json", "SDKSettings.plist")):
        raise ValueError(f"SDK 不完整或尚未安装：{path}")
    return {"sdk": name, "sdkVersion": version, "sdkPath": str(path),
            "xcode": capture("xcodebuild", "-version").decode().strip()}


def normalized_version(value):
    parts = [int(n) for n in value.split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return parts


def check_archive(archive, sdk, channel="internal"):
    scheme, configuration = build_target(channel)
    metadata = plistlib.loads((archive / "Info.plist").read_bytes())
    properties = metadata["ApplicationProperties"]
    app = archive / "Products" / "Applications" / "ZenApp.app"
    if metadata.get("SchemeName") != scheme or properties.get("ApplicationPath") != "Applications/ZenApp.app":
        raise ValueError(f"归档缺少 {scheme} 的主程序记录")
    bundle_id = check_bundle(app, False, expected_id=properties["CFBundleIdentifier"],
                             expected_build=properties["CFBundleVersion"],
                             expected_version=properties["CFBundleShortVersionString"], channel=channel)
    binaries = []
    for bundle in [app, *sorted((app / "PlugIns").glob("*.appex"))]:
        info = plistlib.loads((bundle / "Info.plist").read_bytes())
        expected_type = "APPL" if bundle == app else "XPC!"
        if info.get("CFBundlePackageType") != expected_type:
            raise ValueError(f"{bundle.name} 的编译产品类型不符")
        executable = bundle / info["CFBundleExecutable"]
        commands = capture("xcrun", "vtool", "-arch", "arm64", "-show-build", str(executable)).decode()
        version = re.search(r"^\s*sdk\s+([0-9.]+)\s*$", commands, re.MULTILINE)
        if (not re.search(r"^\s*platform\s+(?:IOS|2)\s*$", commands, re.MULTILINE | re.IGNORECASE)
                or not version or normalized_version(version[1]) != normalized_version(sdk["sdkVersion"])):
            raise ValueError(f"{bundle.name} 的 arm64 iOS Mach-O 构建版本不匹配")
        binaries.append({"bundle": info["CFBundleIdentifier"], "executable": executable.name,
                         "arch": "arm64", "platform": "iOS", "sdk": version[1]})
    return {**sdk, "scheme": scheme, "configuration": configuration, "codeSigning": False,
            "bundleID": bundle_id, "binaries": binaries}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["sdk", "sim", "device"])
    parser.add_argument("--channel", choices=CHANNELS, default="internal")
    parser.add_argument("--check-intervals", action="store_true", help="模拟器启动时记录系统一次性调度区间")
    parser.add_argument("--pro-max", action="store_true", help="改用 6.9 英寸模拟器截图")
    parser.add_argument("--udid", help="指定要测试的现有目标")
    parser.add_argument("--launch", action="store_true", help="安装构建并启动主程序")
    parser.add_argument("--require-sdk-major", type=int, help="限制所选 SDK 的主版本（无签名归档可省略）")
    parser.add_argument("--strict-concurrency", action="store_true", help="启用 Swift 完整并发检查，将 Swift 警告视为错误")
    parser.add_argument("--archive", type=Path, help="保留无签名验收归档，目标为新的 .xcarchive 路径")
    parser.add_argument("--report", type=Path, help="成功时保存无签名原生验收 JSON")
    args = parser.parse_args()
    scheme, configuration = build_target(args.channel)
    if args.check_intervals and (args.mode != "sim" or not args.launch):
        parser.error("--check-intervals 只用于 sim --launch")
    if args.pro_max and args.mode != "sim":
        parser.error("--pro-max 仅限模拟器")
    if args.mode == "sdk" and (args.launch or args.udid):
        parser.error("sdk 只执行无签名归档")
    if args.mode != "sdk" and (args.archive or args.report):
        parser.error("--archive 和 --report 用于 sdk 模式")
    if args.mode == "device" and not args.udid:
        parser.error("device 需要 --udid")
    if args.archive and (args.archive.suffix != ".xcarchive" or args.archive.exists()):
        parser.error("--archive 需要新的 .xcarchive 路径")
    if platform.system() != "Darwin":
        raise ValueError("原生验收需要安装 Xcode 的 Mac")

    name = "iphonesimulator" if args.mode == "sim" else "iphoneos"
    details = sdk_details(name, args.require_sdk_major)
    print(details["xcode"], f"\n{name} SDK {details['sdkVersion']} · {details['sdkPath']}", flush=True)
    destination = "generic/platform=iOS"
    if args.mode != "sdk":
        identifier, system = simulator(args.udid, args.pro_max) if args.mode == "sim" else physical(args.udid)
        destination = f"id={identifier}"
        model = "iPhone 16 Pro Max" if args.pro_max else "iPhone 16 Pro"
        print(f"{model} · {system} · {identifier}", flush=True)
    with tempfile.TemporaryDirectory(prefix="zen-apple-") as scratch:
        derived = Path(scratch) / "DerivedData"
        command = ["xcodebuild", "-project", str(ROOT / "ZenPoC.xcodeproj"), "-scheme", scheme,
                   "-configuration", configuration, "-sdk", name, "-destination", destination,
                   "-derivedDataPath", str(derived)]
        if args.strict_concurrency:
            command.extend(["SWIFT_STRICT_CONCURRENCY=complete", "SWIFT_TREAT_WARNINGS_AS_ERRORS=YES"])
        if args.mode == "sdk":
            archive = args.archive.resolve() if args.archive else Path(scratch) / f"{scheme}.xcarchive"
            archive.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([*command, "-archivePath", str(archive), "CODE_SIGNING_ALLOWED=NO", "archive"], check=True)
            report = check_archive(archive, details, args.channel)
            if args.strict_concurrency:
                report["strictConcurrency"] = "complete"
                report["swiftWarningsAsErrors"] = True
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(json.dumps(report, indent=2) + "\n")
            print(f"{scheme} 无签名归档通过。已核对 {len(report['binaries'])} 个 arm64 iOS 产品、图标及隐私清单。")
            return
        if args.mode == "sim" and platform.machine() == "arm64":
            command.extend(["ARCHS=arm64", "ONLY_ACTIVE_ARCH=YES"])
        subprocess.run([*command, "build"], check=True)
        app = derived / "Build" / "Products" / f"{configuration}-{name}" / "ZenApp.app"
        bundle_id = check_bundle(app, args.mode == "device", channel=args.channel)
        print("主程序及三个嵌入扩展校验通过。", flush=True)
        if args.launch and args.mode == "sim":
            subprocess.run(["xcrun", "simctl", "bootstatus", identifier, "-b"], check=True)
            subprocess.run(["xcrun", "simctl", "install", identifier, str(app)], check=True)
            flags = ["--check-intervals"] if args.check_intervals else []
            subprocess.run(["xcrun", "simctl", "launch", identifier, bundle_id, *flags], check=True)
        elif args.launch:
            subprocess.run(["xcrun", "devicectl", "device", "install", "app", "--device", identifier,
                            str(app)], check=True)
            subprocess.run(["xcrun", "devicectl", "device", "process", "launch", "--device",
                            identifier, bundle_id], check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError, plistlib.InvalidFileException) as error:
        sys.exit(str(error))
