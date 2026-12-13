"""Prepare and verify internal or App Store builds. Only publish contacts Apple."""
import argparse
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
from uuid import UUID

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "validation/apple"))
from check import (APP_GROUP, CHANNELS, EXTENSIONS, FAMILY, build_target, check_archive,
                   check_bundle, sdk_details, validate_configuration)


def workflow_note(message):
    """Emit only non-sensitive progress and next steps for the phone operator."""
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    try:
        with open(summary, "a", encoding="utf-8") as target:
            target.write(message + "\n\n")
    except OSError:
        # Never turn an accepted upload into a failed run by retrying for a note.
        print("未能保存运行摘要，请查看上方的步骤结果。", flush=True)


def archive_path(work, channel="internal"):
    return work / (build_target(channel)[0] + ".xcarchive")


def app_in(archive):
    return archive / "Products/Applications/ZenApp.app"


def info(bundle):
    return plistlib.loads((bundle / "Info.plist").read_bytes())


def component_bundles(app):
    return [*(app / "PlugIns" / (name + ".appex") for name in EXTENSIONS), app]


def requested_entitlements(name, group):
    source = PROJECT / "Config" / (name + ".entitlements")
    declared = plistlib.loads(source.read_bytes())
    expected = {FAMILY: True}
    if name in ("ZenApp", "ZenMonitor", "ZenShieldAction"):
        expected[APP_GROUP] = ["$(ZEN_APP_GROUP)"]
    if declared != expected:
        raise ValueError(f"{name} 权限声明与分发检查不一致，请先核对该 target。")
    if APP_GROUP in declared:
        declared[APP_GROUP] = [group]
    return declared


def stamp_archive(archive, work):
    # Xcode's distribution export reads the entitlements on the archived code.
    # The intermediate local seals use no Apple identity. Export must replace them.
    app = app_in(archive)
    group = info(app)["ZenAppGroup"]
    for bundle in component_bundles(app):  # embedded extensions before their host
        declared = requested_entitlements(bundle.stem, group)
        entitlement_file = work / (bundle.stem + ".entitlements")
        entitlement_file.write_bytes(plistlib.dumps(declared))
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none",
                        "--generate-entitlement-der", "--entitlements", str(entitlement_file), str(bundle)], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(bundle)], check=True)
        embedded = subprocess.check_output(["codesign", "-d", "--entitlements", "-", "--xml", str(bundle)])
        if plistlib.loads(embedded) != declared:
            raise ValueError(f"{bundle.name} 归档中读回的权限不符。")


def prepare(work, build, channel="internal"):
    scheme, configuration = build_target(channel)
    if not re.fullmatch(r"[1-9][0-9]{0,3}(?:\.(?:0|[1-9][0-9]?)){0,2}", build):
        raise ValueError("构建号需符合 CFBundleVersion 格式，例如 2.1。")
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    sdk = sdk_details("iphoneos", 27)
    archive = archive_path(work, channel)
    # actool enumerates simulator pairs even for a generic device archive.
    # Initialize the runner's fresh CoreSimulator service before actool starts.
    subprocess.run(["xcrun", "simctl", "list", "--json"], check=True,
                   stdout=subprocess.DEVNULL, timeout=45)
    subprocess.run(["xcodebuild", "-project", str(PROJECT / "ZenPoC.xcodeproj"),
                    "-scheme", scheme, "-configuration", configuration,
                    "-sdk", "iphoneos", "-destination", "generic/platform=iOS",
                    "-derivedDataPath", str(work / "DerivedData"), "-archivePath", str(archive),
                    "CURRENT_PROJECT_VERSION=" + build, "CODE_SIGNING_ALLOWED=NO", "archive"], check=True)
    report = check_archive(archive, sdk, channel)
    app = app_in(archive)
    if info(app)["CFBundleVersion"] != build:
        raise ValueError("归档构建号与本次 GitHub 运行不符。")
    stamp_archive(archive, work)
    # Validate the two Apple-supplied tools/options used by the credentialed stage.
    help_text = subprocess.run(["xcodebuild", "-help"], text=True, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, check=True).stdout
    if "testFlightInternalTestingOnly" not in help_text:
        raise ValueError("当前 Xcode 无法按内部 TestFlight 选项导出。")
    upload_help = subprocess.run(["xcrun", "altool", "--help"], text=True, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT).stdout
    if not all(option in upload_help for option in ("--upload-app", "--apiKey", "--apiIssuer")):
        raise ValueError("当前 Xcode 上传工具缺少已配置的 IPA 上传或团队 API 认证选项。")
    print(f"{scheme}/{configuration} 发布预检通过：{report['bundleID']}，构建 {build}，iOS SDK {sdk['sdkVersion']}，"
          f"{len(report['binaries'])} 个 arm64 产品的归档权限已读回。")


    workflow_note(f"### {configuration} 归档通过 · {build}\n\n"
                  f"主程序与三个扩展的架构、图标、版本和权限声明已核对。"
                  "归档预检不需要 Apple 密钥。只有上传步骤成功后，才会在 TestFlight 出现构建。")


def apple_credentials():
    values = {name: os.environ.pop(name, "").strip() for name in
              ("APPLE_TEAM_ID", "ASC_KEY_ID", "ASC_ISSUER_ID", "ASC_PRIVATE_KEY")}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ValueError("请在 testflight 环境填写：" + ", ".join(missing))
    if not all(re.fullmatch(r"[A-Z0-9]{10}", values[k]) for k in ("APPLE_TEAM_ID", "ASC_KEY_ID")):
        raise ValueError("Team ID 与 Key ID 均应为 Apple 分配的十位标识。")
    issuer = str(UUID(values["ASC_ISSUER_ID"]))
    pem = values["ASC_PRIVATE_KEY"].replace("\r\n", "\n")
    if not (pem.startswith("-----BEGIN PRIVATE KEY-----\n") and pem.endswith("\n-----END PRIVATE KEY-----")):
        raise ValueError("ASC_PRIVATE_KEY 需要完整的 .p8 PEM 文本，包括首尾两行。")
    return values["APPLE_TEAM_ID"], values["ASC_KEY_ID"], issuer, pem


def export_options(team, channel="internal"):
    build_target(channel)
    return {"method": "app-store-connect", "destination": "export", "teamID": team,
            "signingStyle": "automatic", "manageAppVersionAndBuildNumber": False,
            "testFlightInternalTestingOnly": channel == "internal"}


def only(paths, description):
    matches = list(paths)
    if len(matches) != 1:
        raise ValueError(f"预期一份{description}，找到 {len(matches)} 份。")
    return matches[0]


def verify_export(ipa, scratch, expected, team, channel="internal"):
    unpacked = scratch / "unpacked"
    subprocess.run(["ditto", "-x", "-k", str(ipa), str(unpacked)], check=True)
    app = only((unpacked / "Payload").glob("*.app"), "主程序")
    check_bundle(app, True, expected_team=team, expected_group=expected["ZenAppGroup"],
                 expected_id=expected["CFBundleIdentifier"], expected_build=expected["CFBundleVersion"],
                 expected_version=expected["CFBundleShortVersionString"], distribution=True, channel=channel)
    for bundle in component_bundles(app):
        # Reject a local/ad hoc seal or a leaf unrelated to the embedded profile.
        with tempfile.TemporaryDirectory(dir=scratch) as certificates:
            subprocess.run(["codesign", "-d", "--extract-certificates", str(bundle)], cwd=certificates, check=True)
            leaf = Path(certificates) / "codesign0"
            profile = plistlib.loads(subprocess.check_output(
                ["security", "cms", "-D", "-i", str(bundle / "embedded.mobileprovision")]))
            if not leaf.is_file() or leaf.read_bytes() not in profile.get("DeveloperCertificates", []):
                raise ValueError(f"{bundle.name} 的签名证书与 Apple 分发描述文件不匹配。")
    print("已核对导出 IPA 的团队、四个签名及分发描述文件、Family Controls 和共享 App Group。", flush=True)


def publish(work, channel="internal"):
    scheme, _ = build_target(channel)
    team, key_id, issuer, pem = apple_credentials()
    archive = archive_path(work, channel)
    if info(archive).get("SchemeName") != scheme:
        raise ValueError("归档方案与上传渠道不匹配")
    expected = info(app_in(archive))
    validate_configuration(expected, channel)
    with tempfile.TemporaryDirectory(prefix="zen-upload-") as tmp:
        scratch = Path(tmp)
        keys = scratch / "private_keys"
        keys.mkdir(mode=0o700)
        key_path = keys / f"AuthKey_{key_id}.p8"
        with os.fdopen(os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(pem + "\n")
        subprocess.run(["openssl", "pkey", "-in", str(key_path), "-noout"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        options = scratch / "ExportOptions.plist"
        options.write_bytes(plistlib.dumps(export_options(team, channel)))
        exported = scratch / "export"
        subprocess.run(["xcodebuild", "-exportArchive", "-archivePath", str(archive),
                        "-exportPath", str(exported), "-exportOptionsPlist", str(options),
                        "-allowProvisioningUpdates", "-authenticationKeyPath", str(key_path),
                        "-authenticationKeyID", key_id, "-authenticationKeyIssuerID", issuer], check=True)
        ipa = only(exported.glob("*.ipa"), "导出的 IPA")
        verify_export(ipa, scratch, expected, team, channel)
        subprocess.run(["xcrun", "altool", "--upload-app", "-f", str(ipa), "-t", "ios",
                        "--apiKey", key_id, "--apiIssuer", issuer],
                       cwd=scratch, env={**os.environ, "API_PRIVATE_KEYS_DIR": str(keys)}, check=True)
        version = expected["CFBundleVersion"]
        print(f"Apple 的上传工具已接受构建 {version}。请到 TestFlight 查看处理状态。")
        usage = ("仅限内部测试，选择 5 分钟先验证恢复。" if channel == "internal" else
                 "正式候选版。先在 TestFlight 验收同一构建，再在 App Store Connect 手动送审。")
        workflow_note(f"### 上传工具已接受构建 {version}\n\n{usage} "
                      "请在 [App Store Connect](https://appstoreconnect.apple.com/apps) 里查看处理状态并加入内部组。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("work", type=Path)
    prep.add_argument("--build", required=True)
    upload = commands.add_parser("publish")
    upload.add_argument("work", type=Path)
    for command in (prep, upload):
        command.add_argument("--channel", choices=CHANNELS, default="internal")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.work.resolve(), args.build, args.channel)
    else:
        publish(args.work.resolve(), args.channel)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, plistlib.InvalidFileException) as exc:
        # Keep secrets, command arguments and raw Apple errors out of the summary.
        if sys.argv[1:2] == ["publish"]:
            workflow_note("### 未确认上传完成\n\n先在 TestFlight 核对本次构建号，避免重复上传。"
                          "如果构建尚未到达，请检查 testflight 环境四项配置、四个 ID 的分发权限、"
                          "App Group 和云签名权限。[查看安装指南](https://github.com/JoJoJoinme/ZenPoC/blob/master/distribution/iphone.md)")
        else:
            workflow_note("### 归档预检未完成\n\n本步骤不会上传到 Apple。请查找上方首条编译或校验错误。")
        sys.exit(str(exc))
