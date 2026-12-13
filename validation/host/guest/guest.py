"""Spawn only an isolated, non-networked TCG guest. No host devices or mounts."""

import codecs
import hashlib
import json
import os
import re
import select
import shutil
import subprocess
import time
from pathlib import Path

if not __debug__:
    raise RuntimeError("Enable assertions to run the guest replay")
base = Path(os.environ["ZEN_VM"]).resolve()
(kernel,) = base.glob("vmlinuz*")
qemu = shutil.which("qemu-system-x86_64")
mke2fs = shutil.which("mke2fs")
if not qemu or not mke2fs:
    raise RuntimeError("QEMU and mke2fs must be on PATH")
env = dict(os.environ)
if os.environ.get("ZEN_GUEST_TOOLS_LIB"):
    env["LD_LIBRARY_PATH"] = os.environ["ZEN_GUEST_TOOLS_LIB"]


class Guest:
    def __init__(self, work, clock_trial=False):
        self.clock_trial = clock_trial
        assert work.is_dir() and work.resolve().parent == base
        self.work = work
        self.disk = work / "data.raw"
        if self.disk.exists():
            raise RuntimeError("Use a fresh trial directory")
        with self.disk.open("xb") as out:
            out.truncate(48 * 1024 * 1024)
        subprocess.run(
            [mke2fs, "-q", "-t", "ext4", "-F", "-E", "lazy_itable_init=0,lazy_journal_init=0", self.disk],
            env=env,
            check=True,
        )
        self.report = {
            "trial": work.name,
            "scope": "TCG guest, no virtual NIC, ext4, real Linux reboots, synthetic services and host-triggered callbacks.",
            "physicalDevice": False,
            "appleScreenTime": False,
            "kernel": kernel.name,
            "qemu": subprocess.check_output([qemu, "--version"], env=env, text=True).splitlines()[0],
            "binaries": {
                n: hashlib.sha256((base / "fs/test" / n).read_bytes()).hexdigest()
                for n in ("host", "extension")
            },
            "events": [],
        }
        self.proc = None
        self.raw = (work / "console.txt").open("x")
        self.start = time.monotonic()

    def step(self, name, **payload):
        event = {
            "action": name,
            "outsideTime": round(time.time(), 3),
            "elapsed": round(time.monotonic() - self.start, 3),
            **payload,
        }
        self.report["events"].append(event)
        print(
            self.work.name,
            name,
            round(event["elapsed"], 1),
            event.get("slot", ""),
            event.get("snapshot", {}).get("phase", ""),
            event.get("guestAge", ""),
            flush=True,
        )
        f = self.work / "proof.json"
        pending = f.with_suffix(".partial")
        pending.write_text(json.dumps(self.report, indent=2, ensure_ascii=False) + "\n")
        pending.replace(f)
        return event

    def until(self, token, budget):
        start = time.monotonic()
        buf = ""
        while token not in buf:
            left = budget - (time.monotonic() - start)
            if left <= 0 or not select.select([self.proc.stdout], [], [], left)[0]:
                raise TimeoutError(str((token, buf[-840:])))
            chunk = os.read(self.proc.stdout.fileno(), 32768)
            if not chunk:
                raise RuntimeError("Guest stopped " + str((self.proc.poll(), buf[-420:])))
            t = self.decoder.decode(chunk).replace("\r", "")
            self.raw.write(t)
            self.raw.flush()
            buf += t
            if "Kernel panic" in buf:
                raise RuntimeError(buf[-420:])
        return buf

    def stamp(self, block):
        m = re.findall(r"STAMP ([a-f0-9-]{36}) ([0-9.]+) (\d+) ([^\n]+)", block)
        if not m:
            raise RuntimeError("Missing guest stamp " + str(block[-450:]))
        boot, age, date, ifaces = m[-1]
        assert ifaces.strip() == "lo", ifaces
        return dict(guestBoot=boot, guestAge=float(age), guestTime=int(date), net=ifaces.strip())

    def boot(self):
        assert self.proc is None
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        clock_flag = " zen_poc_clock=1" if self.clock_trial else ""
        firmware = []
        if os.environ.get("ZEN_QEMU_DATA"):
            firmware = ["-L", os.environ["ZEN_QEMU_DATA"], "-bios", os.environ["ZEN_QEMU_BIOS"]]
        args = [
            qemu,
            "-machine",
            "pc,accel=tcg",
            "-cpu",
            "max",
            "-smp",
            "1",
            "-m",
            "512M",
            "-kernel",
            kernel,
            "-initrd",
            base / "initrd.cpio",
            "-append",
            "console=ttyS0,115200 quiet loglevel=3 panic=-1 rdinit=/init zen_poc_lab=1 random.trust_cpu=on"
            + clock_flag,
            *firmware,
            "-drive",
            f"if=virtio,file={self.disk},format=raw,cache=writethrough",
            "-nodefaults",
            "-display",
            "none",
            "-no-reboot",
            "-nic",
            "none",
            "-rtc",
            "base=utc,clock=host",
            "-serial",
            "stdio",
            "-monitor",
            "none",
        ]
        self.proc = subprocess.Popen(
            args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0
        )
        buf = self.until("LAB_READY", 85)
        self.step("boot", **self.stamp(buf))

    def command(self, verb, slot="a", seconds=0):
        assert re.fullmatch(r"[a-h]", slot) and verb in (
            "arm",
            "inspect",
            "callback",
            "deadline",
            "warning",
            "backup",
            "manual",
            "drop",
            "sync",
            "witness",
            "halt",
            "plus",
            "minus",
        )
        if verb in ("plus", "minus") and not self.clock_trial:
            raise ValueError("Not a clock experiment")
        assert type(seconds) == int
        self.proc.stdin.write(f"{verb} {slot} {seconds}\n".encode())
        buf = self.until(f"FINISHED {verb} {slot} 0", 45)
        obs = self.stamp(buf)
        if verb in ("arm", "inspect"):
            assert "error" not in buf.lower(), buf[-750:]
            rows = [json.loads(x) for x in buf.splitlines() if x.startswith("{")]
            assert len(rows) == 1, buf[-680:]
            obs["snapshot"] = rows[0]
        if verb == "arm":
            assert "STOP_CODE 137" in buf and rows[0]["startReturned"], buf[-690:]
            obs["exitSignal"] = 9
            obs["duration"] = seconds
        if verb == "witness":
            obs["sha256"] = re.search(r"([a-f0-9]{64})\s+/state/", buf)[1]
        if verb == "manual":
            assert "response=close" in buf
        if verb == "halt":
            assert "UNMOUNTED" in buf
        return self.step(verb, slot=slot, **obs)

    def stop(self, graceful=False):
        if self.proc is None:
            return
        try:
            if graceful:
                self.command("halt")
        finally:
            self.proc.kill()
            self.proc.wait(timeout=20)
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc = None
            self.step("cleanStop" if graceful else "abruptStop")

    def close(self):
        if self.proc is not None:
            self.stop()
        self.raw.close()
