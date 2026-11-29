"""Launch the Acceptance build on an available iOS 27 / iPhone 16 Pro simulator."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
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
        if runtime.get("isAvailable") and runtime["identifier"].startswith("com.apple.CoreSimulator.SimRuntime.iOS-27") and version[0] == 27:
            candidates.append((version, runtime["identifier"]))
    if not candidates:
        raise ValueError("此 Xcode 没有可用的 iOS 27 模拟器运行时。")
    # Prefer an existing device. CI workers are ephemeral; otherwise create one.
    for _, runtime_id in sorted(candidates, reverse=True):
        for dev in inventory["devices"].get(runtime_id, []):
            if dev.get("isAvailable") and dev.get("deviceTypeIdentifier") == MODEL:
                return dev["udid"], runtime_id
    runtime_id = max(candidates)[1]
    return simctl("create", "ZenAcceptance", MODEL, runtime_id), runtime_id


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


if __name__ == "__main__":
    main()
