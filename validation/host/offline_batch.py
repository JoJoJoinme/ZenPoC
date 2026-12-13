"""Run the real-time Swift replays in network-isolated Linux subprocesses and attest each exit."""
import argparse
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from verify_timing import BUILDS, FIELDS, MINUTES, verify, verify_all

HERE = Path(__file__).resolve().parent
FILTER_CHECK = "Verified ENETUNREACH for IPv4, IPv6, TCP and UDP at socket creation"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_one(output, build, name, mode, minutes):
    stem = name + "-" + mode + "-" + str(minutes)
    log = output / (stem + ".log")
    detail = output / (stem + ".json")
    cmd = [sys.executable, "-u", "-B", str(HERE / "offline.py"), mode, str(build), str(detail), str(minutes * 60)]
    start = time.monotonic()
    with log.open("x") as stream:
        child = subprocess.run(cmd, env=dict(os.environ, ZEN_BUILD=str(build)), timeout=minutes * 60 + 240,
                               stdout=stream, stderr=subprocess.STDOUT)
    elapsed = round(time.monotonic() - start, 3)
    (output / (stem + ".status")).write_text(str(child.returncode) + "\n")
    child.check_returncode()
    transcript = log.read_text()
    rows = list(verify(detail, name, mode, minutes))
    markers = transcript.count(FILTER_CHECK)
    assert markers == 3 and transcript.rstrip().endswith(FILTER_CHECK)
    assert "PASS:" in transcript and "Traceback" not in transcript
    assert elapsed >= minutes * 60 + 59
    return stem, {"build": name, "mode": mode, "minutes": minutes, "exit": child.returncode,
                  "elapsed": elapsed, "networkChecks": markers, "cases": len(rows),
                  "logSHA256": digest(log), "observationSHA256": digest(detail)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("debug", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    builds = {k: getattr(args, k).resolve() for k in BUILDS}
    assert len(set(builds.values())) == 2
    dest = args.out.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    hashes = {kind: {n: digest(folder / n) for n in ("host", "extension")} for kind, folder in builds.items()}
    runs = {}
    proof = {"binaries": hashes, "runs": runs, "complete": False}
    failed = []
    with ThreadPoolExecutor(max_workers=4 * len(MINUTES)) as pool:
        jobs = {}
        for minutes, name, mode in itertools.product(reversed(MINUTES), BUILDS, ("strict", "timed")):
            key = name + "-" + mode + "-" + str(minutes)
            print("begin", key, flush=True)
            job = pool.submit(run_one, dest, builds[name], name, mode, minutes)
            jobs[job] = key
            # Keep the four launch groups for each duration slightly apart.
            time.sleep(.3)
        for job in as_completed(jobs):
            try:
                name, result = job.result()
                assert name == jobs[job] and result["cases"] in (5, 7)
                runs[name] = result
                print("verified", name, result["exit"], result["elapsed"], "seconds", flush=True)
            except Exception as exc:
                failed.append(jobs[job])
                print("failure", jobs[job], repr(exc), file=sys.stderr, flush=True)
            (dest / "batch.json").write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n")
    if failed or len(runs) != len(jobs):
        raise RuntimeError(f"Check these logs: {failed}")
    for kind, path in builds.items():
        assert all(digest(path / n) == h for n, h in hashes[kind].items())
    rows = verify_all(dest)
    assert len(rows) == 144 and sum(r[5] == "LOCKED" for r in rows) == 24
    with (dest / "offline.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    proof["complete"] = True
    proof["csvSHA256"] = digest(dest / "offline.csv")
    (dest / "batch.json").write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n")
    print("Verified all 24 process exits, 144 offline cases and 24 manual recovery controls.")


if __name__ == "__main__":
    if not __debug__ or not sys.platform.startswith("linux"):
        raise SystemExit("Use Linux with assertions enabled")
    main()
