"""Launch the actual app, capture screenshots and check iOS 27 calendar windows."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from check import CHANNELS, ROOT

MODEL = "com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro"


def simctl(*args):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True).strip()


def destination(pro_max=False):
    model = MODEL + ("-Max" if pro_max else "")
    label = "iPhone 16 Pro Max" if pro_max else "iPhone 16 Pro"
    inventory = json.loads(simctl("list", "--json"))
    candidates = []
    for runtime in inventory["runtimes"]:
        version = tuple(map(int, runtime["version"].split(".")))
        runtime_id = runtime["identifier"]
        if not runtime.get("isAvailable") or not runtime_id.startswith("com.apple.CoreSimulator.SimRuntime.iOS-") or version[0] != 27:
            continue
        supported = runtime.get("supportedDeviceTypes", [])
        types = {item.get("identifier") if isinstance(item, dict) else item for item in supported}
        if types and model not in types:
            print(f"略过 {runtime_id}，该运行时列出的机型没有 {label}。", flush=True)
            continue
        candidates.append((model in types, version, runtime_id))
    if not candidates:
        raise ValueError(f"此 Xcode 没有可用于 {label} 的 iOS 27 模拟器运行时。")
    ordered = [entry[2] for entry in sorted(candidates, reverse=True)]
    for runtime_id in ordered:
        for dev in inventory["devices"].get(runtime_id, []):
            if dev.get("isAvailable") and dev.get("deviceTypeIdentifier") == model:
                return dev["udid"], runtime_id
    failures = []
    for runtime_id in ordered:
        created = subprocess.run(["xcrun", "simctl", "create", "ZenAcceptance", model, runtime_id],
                                 text=True, capture_output=True)
        if created.returncode == 0:
            return created.stdout.strip(), runtime_id
        failures.append(f"{runtime_id}: {created.stderr.strip() or created.stdout.strip()}")
        print(f"创建目标失败，继续检查下一运行时。{failures[-1]}", flush=True)
    raise RuntimeError(f"没有运行时成功创建 {label}。\n" + "\n".join(failures))


def probe_schedules(device, runtime, out):
    # The calendar probe uses its own executable and runs while CoreSimulator
    # installs the app. Its result and UI evidence are collected independently.
    report = {"runtime": runtime, "device": device, "framework": "DeviceActivity",
              "api": "DeviceActivitySchedule.nextInterval", "registration": "notRequested"}
    stage = "sdk"
    try:
        sdk = subprocess.check_output(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
                                      text=True).strip()
        with tempfile.TemporaryDirectory(prefix="zen-next-interval-") as scratch:
            executable = Path(scratch) / "ZenNextIntervalProbe"
            command = ["xcrun", "--sdk", "iphonesimulator", "swiftc", "-swift-version", "5",
                       "-sdk", sdk, "-target", "arm64-apple-ios16.0-simulator",
                       "-o", str(executable)]
            command.extend(str(ROOT / "Shared" / f) for f in
                           ["DeviceActivityScheduler.swift", "ZenPolicy.swift", "ZenSession.swift"])
            command.append(str(ROOT / "validation/apple/schedule_probe/main.swift"))
            stage = "compile"
            subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
            stage = "sign"
            subprocess.run(["codesign", "--force", "--sign", "-", str(executable)], check=True,
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            stage = "spawn"
            process = subprocess.run(["xcrun", "simctl", "spawn", device, str(executable)],
                                     text=True, capture_output=True, timeout=220, check=True)
        stage = "readResult"
        trials = json.loads(process.stdout)
        report["trials"] = trials
        for trial in trials:
            for window in trial["windows"]:
                print(f"{trial['durationSeconds']} s {window['kind']}: "
                      f"expected {window['startUTCSeconds']}..{window['endUTCSeconds']}, "
                      f"returned {window.get('returnedStartUTCSeconds')}..{window.get('returnedEndUTCSeconds')}, "
                      f"matches={window['matches']}", flush=True)
        report["status"] = "matched" if {t["durationSeconds"] for t in trials} == {300, 960, 1800, 3600, 5400, 7200} and all(
            len(t["windows"]) == 2 and
            all(w["matches"] for w in t["windows"]) for t in trials
        ) else "mismatch"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report.update(status="unavailable", stage=stage, error=str(exc),
                      diagnostic=str(getattr(exc, "stderr", "") or "")[-8000:])
    (out / "next-interval.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(f"DeviceActivitySchedule.nextInterval: {report['status']} · next-interval.json", flush=True)
    if report["status"] != "matched":
        raise RuntimeError("调度窗口探针未通过，请查看 next-interval.json。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--channel", choices=CHANNELS, default="internal")
    parser.add_argument("--pro-max", action="store_true")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    device, runtime = destination(args.pro_max)
    model = "iPhone 16 Pro Max" if args.pro_max else "iPhone 16 Pro"
    print(f"{model} · {runtime} · {device}", flush=True)
    # Keep live xcodebuild output if the worker is interrupted during compilation.
    command = [sys.executable, "-u", "-B", str(ROOT / "validation/apple/check.py"),
               "sim", "--udid", device, "--require-sdk-major", "27", "--launch", "--channel", args.channel]
    if args.pro_max:
        command.append("--pro-max")
    pid = None
    bundle_id = None
    probe = None
    with ThreadPoolExecutor(max_workers=1) as pool, subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as child:
        for line in child.stdout:
            print(line, end="", flush=True)
            if line.strip() == "ZEN_SIMULATOR_BOOTED" and probe is None:
                probe = pool.submit(probe_schedules, device, runtime, out)
            match = re.fullmatch(r"([A-Za-z0-9.-]+): (\d+)", line.strip())
            if match:
                bundle_id, pid = match[1], int(match[2])
        if child.wait():
            raise RuntimeError("模拟器上的构建、安装或启动失败。")
    if not pid:
        raise RuntimeError("没有收到 simctl launch 返回的进程号。")
    # Standard status bar for store assets. No changes to app data or permissions.
    subprocess.run(["xcrun", "simctl", "status_bar", device, "override",
                    "--time", "9:41", "--batteryState", "discharging", "--batteryLevel", "100",
                    "--cellularBars", "4", "--wifiBars", "3"], check=False)
    time.sleep(6)
    os.kill(pid, 0)  # CoreSimulator app processes run on the macOS host.
    simctl("io", device, "screenshot", str(out / "simulator.png"))
    (out / "destination.txt").write_text(f"{runtime}\n{model}\n{device}\nPID {pid}\n")
    print(f"{args.channel} 已保存实际首页截图。", flush=True)
    if args.channel == "release" and args.pro_max:
        for screen in ("setup", "help"):
            launch = simctl("launch", "--terminate-running-process", device, bundle_id,
                            "--show-" + screen, "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN")
            time.sleep(5)
            os.kill(int(launch.split(":")[-1]), 0)
            simctl("io", device, "screenshot", str(out / f"{screen}.png"))
    subprocess.run(["xcrun", "simctl", "status_bar", device, "clear"], check=False)
    if probe is None:
        raise RuntimeError("未收到模拟器启动标志")
    probe.result()


if __name__ == "__main__":
    main()
