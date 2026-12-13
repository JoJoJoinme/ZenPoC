"""Launch the actual app, capture screenshots and check iOS 27 calendar windows."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from check import CHANNELS, ROOT

MODEL = "com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro"


def simctl(*args):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True).strip()


def destination(pro_max=False):
    model = MODEL + ("-Max" if pro_max else "")
    label = "iPhone 16 Pro Max" if pro_max else "iPhone 16 Pro"
    inventory = json.loads(simctl("list", "--json"))
    requested = os.environ.get("ZEN_SIM_RUNTIME")
    candidates = []
    for runtime in inventory["runtimes"]:
        version = tuple(map(int, runtime["version"].split(".")))
        runtime_id = runtime["identifier"]
        if not runtime.get("isAvailable") or not runtime_id.startswith("com.apple.CoreSimulator.SimRuntime.iOS-") or version[0] != 27:
            continue
        if requested and runtime["version"] != requested:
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


def validate_windows(observation, pid):
    if observation["pid"] != pid:
        raise ValueError("调度记录与此次启动的进程不符")
    trials = observation["trials"]
    required = {300, 960, 1800, 3600, 5400, 7200}
    if len(trials) != len(required) or {t["durationSeconds"] for t in trials} != required:
        raise ValueError("调度记录缺少某个时长或含有重复项")
    for trial in trials:
        duration = trial["durationSeconds"]
        start = trial["clickUTCSeconds"]
        end = trial["deadlineUTCSeconds"]
        if not duration <= end - start < duration + 1:
            raise ValueError(f"{duration} 秒的截止时间有误")
        desired = {"primary": (min(start, end - 960), end),
                   "recovery": (end + 45, end + 45 + 960)}
        if len(trial["windows"]) != 2 or {w["kind"] for w in trial["windows"]} != set(desired):
            raise ValueError(f"{duration} 秒的主备窗口缺失或重复")
        for window in trial["windows"]:
            a, b = desired[window["kind"]]
            if (window["matches"] is not True or window.get("warningSeconds") != 30
                    or abs(window["startUTCSeconds"] - a) >= 0.01
                    or abs(window["endUTCSeconds"] - b) >= 0.01
                    or abs(window["returnedStartUTCSeconds"] - a) >= 1
                    or abs(window["returnedEndUTCSeconds"] - b) >= 1):
                raise ValueError(f"{duration} 秒的系统窗口不符，{window}")


def read_schedules(device, runtime, bundle_id, pid, out):
    # Reuse the already-built simulator app. Starting a separate compiler on
    # a cold simulator machine can consume the entire test budget.
    report = {"runtime": runtime, "framework": "DeviceActivity",
              "api": "DeviceActivitySchedule.nextInterval", "registration": "notRequested"}
    try:
        container = Path(simctl("get_app_container", device, bundle_id, "data"))
        artifact = container / "Documents" / "zen-intervals.json"
        for _ in range(40):
            if artifact.exists():
                break
            time.sleep(0.25)
        data = json.loads(artifact.read_text())
        report["trials"] = data["trials"]
        validate_windows(data, pid)
        print("已核对六种时长、十二个主备窗口及截止后 15、45 秒的备用核对安排。", flush=True)
        report["status"] = "matched"
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        report.update(status="unavailable", error=str(exc))
    (out / "next-interval.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(f"DeviceActivitySchedule.nextInterval: {report['status']}", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--channel", choices=CHANNELS, default="internal")
    parser.add_argument("--pro-max", action="store_true")
    parser.add_argument("--screens", action="store_true", help="Capture all three unapproved Release screens")
    parser.add_argument("--lifecycle", action="store_true",
                        help="Terminate the app, then restart the disposable simulator. No active session.")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    device, runtime = destination(args.pro_max)
    model = "iPhone 16 Pro Max" if args.pro_max else "iPhone 16 Pro"
    print(f"{model} · {runtime} · {device}", flush=True)
    # Keep live xcodebuild output if the worker is interrupted during compilation.
    command = [sys.executable, "-u", "-B", str(ROOT / "validation/apple/check.py"),
               "sim", "--udid", device, "--require-sdk-major", "27", "--launch", "--check-intervals", "--channel", args.channel]
    if args.pro_max:
        command.append("--pro-max")
    pid = None
    bundle_id = None
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as child:
        for line in child.stdout:
            print(line, end="", flush=True)
            match = re.fullmatch(r"([A-Za-z0-9.-]+): (\d+)", line.strip())
            if match:
                bundle_id, pid = match[1], int(match[2])
        if child.wait():
            raise RuntimeError("模拟器上的构建、安装或启动失败。")
    if not pid:
        raise RuntimeError("没有收到 simctl launch 返回的进程号。")
    # Standard status bar for store assets. No changes to app data or permissions.
    if args.pro_max or args.screens:
        subprocess.run(["xcrun", "simctl", "status_bar", device, "override",
                    "--time", "9:41", "--batteryState", "discharging", "--batteryLevel", "100",
                    "--cellularBars", "4", "--wifiBars", "3"], check=False)
    time.sleep(6)
    os.kill(pid, 0)  # CoreSimulator app processes run on the macOS host.
    simctl("io", device, "screenshot", str(out / "simulator.png"))
    (out / "destination.txt").write_text(f"{runtime}\n{model}\n{device}\nPID {pid}\n")
    print(f"{args.channel} 已保存实际首页截图。", flush=True)
    report = read_schedules(device, runtime, bundle_id, pid, out)
    if args.channel == "release" and (args.pro_max or args.screens):
        for screen in ("setup", "help"):
            launch = simctl("launch", "--terminate-running-process", device, bundle_id,
                            "--show-" + screen, "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN")
            time.sleep(5)
            os.kill(int(launch.split(":")[-1]), 0)
            simctl("io", device, "screenshot", str(out / f"{screen}.png"))
    if args.pro_max or args.screens:
        subprocess.run(["xcrun", "simctl", "status_bar", device, "clear"], check=False)
    if report["status"] != "matched":
        raise RuntimeError("调度窗口验证失败，请查看 next-interval.json。")

    if args.lifecycle:
        from lifecycle import verify_lifecycle
        verify_lifecycle(device, bundle_id, pid, out, validate_windows)


if __name__ == "__main__":
    main()
