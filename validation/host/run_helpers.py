import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from signal import SIGKILL


class Fixture:
    def __init__(self, build):
        self.root = Path(build).resolve()
        self.tmp = tempfile.TemporaryDirectory(prefix="zen-host-test-")
        self.env = dict(os.environ, ZEN_REVIEW_SANDBOX=self.tmp.name)
        for name in [s for s in self.env if s.startswith("ZEN_REVIEW_") and s != "ZEN_REVIEW_SANDBOX"]:
            self.env.pop(name, None)

    def host(self, *args, auth="approved", failure="", ignore=False):
        env = dict(
            self.env,
            ZEN_REVIEW_AUTH=auth,
            ZEN_REVIEW_FAIL=failure,
            ZEN_REVIEW_IGNORE_SET=str(int(ignore)),
        )
        p = subprocess.run(
            [self.root / "host", *map(str, args)],
            text=True,
            env=env,
            capture_output=True,
            timeout=15,
            check=True,
        )
        return json.loads(p.stdout)

    def callback(self, operation):
        p = subprocess.run(
            [self.root / "extension", operation],
            text=True,
            env=self.env,
            capture_output=True,
            timeout=15,
            check=True,
        )
        return {"stdout": p.stdout.strip(), "stderr": p.stderr.strip()}

    @contextmanager
    def alive(self, *args):
        p = subprocess.Popen(
            [self.root / "host", *map(str, args)],
            text=True,
            env=dict(self.env, ZEN_REVIEW_AUTH="approved"),
            stdout=subprocess.PIPE,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            text = p.stdout.readline()
            if not text:
                raise RuntimeError(p.stderr.read()[:500])
            yield (p, text)
        finally:
            if p.poll() is None:
                p.communicate(input="close\n", timeout=5)
            p.stdout.close()
            p.stdin.close()
            p.stderr.close()

    def arm_and_kill(self, duration, *tokens):
        with self.alive("arm-hold", duration, *tokens) as (child, line):
            record = json.loads(line)
            assert record["modelPhase"] == "LOCKED" and record["registered"] == 2
            child.kill()
            status = child.wait(timeout=5)
            assert status == -SIGKILL
            return record

    def close(self):
        self.tmp.cleanup()
