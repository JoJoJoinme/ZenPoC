"""Launch the Acceptance build on an available iOS 27 / iPhone 16 Pro simulator."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from check import ROOT

MODEL = "com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro"


def simctl(*args):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True).strip()


def destination():
    inventory = json.loads(simctl("list", "--json"))
    candidates = []
    for runtime in inventory["runtimes"]:
        version = tuple(map(int, runtime["version"].split(".")))
        runtime_id = runtime["identifier"]
        if not runtime.get("isAvailable") or not runtime_id.startswith("com.apple.CoreSimulator.SimRuntime.iOS-") or version[0] != 27:
            continue
        supported = runtime.get("supportedDeviceTypes", [])
        types = {item.get("identifier") if isinstance(item, dict) else item for item in supported}
        if types and MODEL not in types:
            print(f"略过 {runtime_id}，该运行时列出的机型没有 iPhone 16 Pro。", flush=True)
            continue
        candidates.append((MODEL in types, version, runtime_id))
    if not candidates:
        raise ValueError("此 Xcode 没有可用于 iPhone 16 Pro 的 iOS 27 模拟器运行时。")
    ordered = [entry[2] for entry in sorted(candidates, reverse=True)]
    for runtime_id in ordered:
        for dev in inventory["devices"].get(runtime_id, []):
            if dev.get("isAvailable") and dev.get("deviceTypeIdentifier") == MODEL:
                return dev["udid"], runtime_id
    failures = []
    for runtime_id in ordered:
        created = subprocess.run(["xcrun", "simctl", "create", "ZenAcceptance", MODEL, runtime_id],
                                 text=True, capture_output=True)
        if created.returncode == 0:
            return created.stdout.strip(), runtime_id
        failures.append(f"{runtime_id}: {created.stderr.strip() or created.stdout.strip()}")
        print(f"创建目标失败，继续检查下一运行时。{failures[-1]}", flush=True)
    raise RuntimeError("没有运行时成功创建 iPhone 16 Pro。\n" + "\n".join(failures))


def probe_schedules(device, runtime, out):
    # Run after the UI screenshot, so native app-launch evidence survives a
    # toolchain, framework or simulator limitation specific to the probe.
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
                                     text=True, capture_output=True, timeout=45, check=True)
        stage = "readResult"
        trials = json.loads(process.stdout)
        report["trials"] = trials
        for trial in trials:
            for window in trial["windows"]:
                print(f"{trial['durationSeconds']} s {window['kind']}: "
                      f"expected {window['startUTCSeconds']}..{window['endUTCSeconds']}, "
                      f"returned {window.get('returnedStartUTCSeconds')}..{window.get('returnedEndUTCSeconds')}, "
                      f"matches={window['matches']}", flush=True)
        report["status"] = "matched" if len(trials) == 2 and all(
            len(t["windows"]) == 2 and
            all(w["matches"] for w in t["windows"]) for t in trials
        ) else "mismatch"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report.update(status="unavailable", stage=stage, error=str(exc),
                      diagnostic=str(getattr(exc, "stderr", "") or "")[-8000:])
    (out / "next-interval.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(f"DeviceActivitySchedule.nextInterval: {report['status']} · next-interval.json", flush=True)
    if report["status"] != "matched":
        raise RuntimeError("已保存主程序启动截图。调度窗口探针未通过；详见 next-interval.json。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=True)
    device, runtime = destination()
    print(f"iPhone 16 Pro · {runtime} · {device}", flush=True)
    # Keep live xcodebuild output if the worker is interrupted during compilation.
    command = [sys.executable, "-u", "-B", str(ROOT / "validation/apple/check.py"),
               "sim", "--udid", device, "--require-sdk-major", "27", "--launch"]
    pid = None
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as child:
        for line in child.stdout:
            print(line, end="", flush=True)
            match = re.fullmatch(r"[A-Za-z0-9.-]+: (\d+)", line.strip())
            if match:
                pid = int(match[1])
        if child.wait():
            raise RuntimeError("模拟器上的构建、安装或启动失败。")
    if not pid:
        raise RuntimeError("没有收到 simctl launch 返回的进程号。")
    time.sleep(3)
    os.kill(pid, 0)  # CoreSimulator app processes run on the macOS host.
    simctl("io", device, "screenshot", str(out / "simulator.png"))
    (out / "destination.txt").write_text(f"{runtime}\niPhone 16 Pro\n{device}\nPID {pid}\n")
    print("Acceptance 进程启动三秒后仍在运行，已保存屏幕截图。", flush=True)
    probe_schedules(device, runtime, out)


if __name__ == "__main__":
    main()
