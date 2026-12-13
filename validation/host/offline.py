"""Run only the designated Linux host tests with all new network sockets denied.
An inherited, process-local seccomp filter never affects the system or existing tests.
"""
import argparse
import ctypes
import ctypes.util
import errno
import os
from pathlib import Path
import socket
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def deny_sockets():
    def check(rc):
        if rc < 0:
            raise OSError(-rc, os.strerror(-rc))

    if not sys.platform.startswith("linux") or not __debug__:
        raise RuntimeError("Requires Linux with Python assertions enabled")
    name = ctypes.util.find_library("seccomp")
    if not name:
        raise RuntimeError("libseccomp is required")
    lib = ctypes.CDLL(name)
    allow = 0x7FFF0000  # SCMP_ACT_ALLOW
    unreachable = 0x00050000 | errno.ENETUNREACH  # SCMP_ACT_ERRNO
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(allow)
    if not ctx:
        raise MemoryError("Cannot create isolated test filter")
    try:
        number = lib.seccomp_syscall_resolve_name(b"socket")
        check(number)
        check(lib.seccomp_rule_add(ctx, unreachable, number, 0))
        check(lib.seccomp_load(ctx))
    finally:
        lib.seccomp_release(ctx)


def verify():
    for family in (socket.AF_INET, socket.AF_INET6):
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            try:
                with socket.socket(family, kind):
                    raise RuntimeError("The test process still has network access")
            except OSError as error:
                if error.errno != errno.ENETUNREACH:
                    raise
    print("Verified ENETUNREACH for IPv4, IPv6, TCP and UDP at socket creation", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("check", "probe", "strict", "timed", "reboot", "sessions"))
    parser.add_argument("args", nargs="*")
    options = parser.parse_args()
    if options.suite == "probe":
        verify()
        sys.exit()
    deny_sockets()
    verify()
    python = [sys.executable, "-u", "-B"]
    subprocess.run([*python, __file__, "probe"], check=True)
    if options.suite != "check":
        name = "test_sessions.py" if options.suite == "sessions" else options.suite + "_replay.py"
        subprocess.run([*python, str(HERE / name), *options.args], check=True)
        verify()
