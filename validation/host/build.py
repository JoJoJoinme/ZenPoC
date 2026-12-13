"""Build a host-only replay against the selected ZenPoC checkout. Linux, Swift 6.x."""

import argparse
import hashlib
import subprocess
from pathlib import Path

here = Path(__file__).resolve().parent
src = here / "src"
parser = argparse.ArgumentParser()
parser.add_argument("build", type=Path)
parser.add_argument("--swiftc", default="swiftc")
args = parser.parse_args()
root = here.parents[1]
build = args.build.resolve()
build.mkdir(parents=True, exist_ok=True)
common = [args.swiftc, "-swift-version", "5", "-I", str(build), "-L", str(build)]
modules = [
    "AuditIO",
    "Combine",
    "Darwin",
    "os",
    "OSLog",
    "FamilyControls",
    "ManagedSettings",
    "DeviceActivity",
]
for name in modules:
    subprocess.run(
        [
            *common,
            "-parse-as-library",
            "-module-name",
            name,
            "-emit-object",
            "-emit-module",
            "-emit-module-path",
            str(build / (name + ".swiftmodule")),
            str(src / (name + ".swift")),
            "-o",
            str(build / (name + ".o")),
        ],
        check=True,
        cwd=build,
    )
objects = [str(build / (name + ".o")) for name in modules]
shared = sorted((root / "Shared").glob("*.swift"))
for path in shared:
    print(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
(build / "Info.plist").write_bytes((src / "Info.plist").read_bytes())
subprocess.run(
    [
        *common,
        "-parse-as-library",
        *map(str, shared),
        str(root / "App/SessionModel.swift"),
        str(src / "Host.swift"),
        *objects,
        "-o",
        str(build / "host"),
    ],
    check=True,
    cwd=build,
)
subprocess.run(
    [
        *common,
        "-parse-as-library",
        "-D",
        "ZEN_MONITOR",
        *map(str, shared),
        str(src / "Extension.swift"),
        str(root / "Monitor/ZenMonitor.swift"),
        str(root / "ShieldAction/ZenShieldAction.swift"),
        *objects,
        "-o",
        str(build / "extension"),
    ],
    check=True,
    cwd=build,
)
subprocess.run(
    [*common, "-parse-as-library", str(root / "Shared/ZenPolicy.swift"),
     str(root / "Shared/ZenSession.swift"), str(src / "TimingGrid.swift"),
     *objects, "-o", str(build / "grid")],
    check=True, cwd=build,
)
subprocess.run(
    [*common, "-parse-as-library", str(root / "Shared/ZenPolicy.swift"),
     str(root / "Shared/ZenSession.swift"), str(root / "Shared/DeviceActivityScheduler.swift"),
     str(src / "ClockBoundaries.swift"), *objects, "-o", str(build / "boundaries")],
    check=True, cwd=build,
)
subprocess.run(
    [*common, "-parse-as-library", *map(str, shared), str(root / "App/SessionModel.swift"),
     str(src / "ModelProbe.swift"), *objects, "-o", str(build / "model-probe")],
    check=True, cwd=build,
)
