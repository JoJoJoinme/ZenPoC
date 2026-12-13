"""Check archived Zen observations offline. Does not call Apple's APIs or certify iOS."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "validation/host/results"
APPLE = ROOT / "validation/apple/results/2026-12-13"
sys.path.insert(0, str(ROOT / "validation/host"))
sys.path.insert(0, str(ROOT / "validation/apple"))
from verify_guest import table as guest_table
from verify_combined import table as rollback_table
from access_order import MINUTES, PATHS
from suspend_replay import table as suspension_table
from late_replay import table as late_table
from verify_timing import FIELDS, verify_all
from ci_simulator import validate_windows
from storage.verify import validate_dates


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def data(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cases(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def check_monitor_store(index, name):
    item = index["runs"][name]
    replay = data(APPLE / name / "expiry.json")
    assert item["conclusion"] == "success" and not item["productDifferencesFromTestVersion"]
    assert not any(replay[key] for key in ("physicalDevice", "authorizationRequested",
                                           "systemWake", "actualSession", "registration"))
    assert replay["monitorSHA256"] == index["sourceFiles"]["Monitor/ZenMonitor.swift"]
    assert replay["model"].endswith(".iPhone-16-Pro") and replay["bundle"] == "dev.zenpoc.expiry.x" + replay["trial"]
    route = replay["route"]
    callbacks = {"ended": ("end", 0), "warning": ("willStart", 15), "backup": ("start", 45)}
    event, delay = callbacks[route]
    records = replay["events"]
    assert [r["stage"] for r in records] == ["building", "created", "warm", "seed", "terminated",
                                             "stopped", "rebooted", "inspect", "waiting", route, "verify", "complete"]
    assert all(a["elapsed"] <= b["elapsed"] for a, b in zip(records, records[1:]))
    steps = {r["stage"]: r for r in records}
    seed, inspect, invoked, final = [steps[k] for k in ("seed", "inspect", route, "verify")]
    assert steps["terminated"]["pid"] == seed["pid"]
    assert steps["warm"]["phaseAfter"] == "IDLE" and steps["warm"]["sessionsAfter"] == 0
    assert len({row["pid"] for row in records if "authorization" in row}) == 5
    version = "27.0" if name.endswith("27.0") else "27.2"
    assert steps["created"]["runtime"].endswith("iOS-" + version.replace(".", "-"))
    for row in (steps["warm"], seed, inspect, invoked, final):
        assert row["trial"] == replay["trial"] and row["authorization"] == "Not Determined"
        assert row["os"].startswith("Version " + version + " ")
    assert seed["tokens"] == inspect["tokens"] == invoked["tokens"] == 0
    assert seed["id"] == inspect["id"] == invoked["id"]
    assert 300 <= seed["deadline"] - seed["start"] < 301
    assert seed["deadline"] == inspect["deadline"] == invoked["deadline"]
    assert inspect["finished"] < seed["deadline"] and invoked["injectedAt"] >= seed["deadline"] + delay
    requested = {"active": True, "category": "all", "automaticTime": "true", "denyRemoval": "true"}
    assert seed["after"] == inspect["before"] == inspect["after"] == invoked["before"] == requested
    assert invoked["phaseBefore"] == "RECOVERING" and invoked["sessionsBefore"] == 1
    clear = {"active": False, "category": "unset", "automaticTime": "unset", "denyRemoval": "unset"}
    assert invoked["after"] == final["before"] == final["after"] == clear
    for row in (invoked, final):
        assert row["phaseAfter"] == "UNLOCKED" and row["sessionsAfter"] == 0
        assert any("EXPIRED clock=" in line for line in row["events"])
        assert any("RECOVERING monitor." + event + "." in line for line in row["events"])
    assert bool(replay.get("prelaunchObserver")) == name.startswith("expiry-ready-")
    if replay.get("prelaunchObserver"):
        assert route == "backup" and invoked["processReadyAt"] < steps["waiting"]["target"] <= invoked["injectedAt"]
    measured = round(invoked["finished"] - seed["deadline"], 4)
    assert measured == item["injectedMonitorCleanupSeconds"] == steps["complete"]["delayToCleanup"]


def check_preflight(preflight):
    assert preflight["operation"] == "check"
    assert not preflight["appStoreConnectUpload"] and not preflight["appleDistributionCodeSigning"]
    assert [(r["job"], r["conclusion"]) for r in preflight["jobs"]] == [("check", "success"), ("upload", "skipped")]
    lines = preflight["logExcerpts"]
    assert len(lines) == 5 and "Ran 19 tests" in lines[0]
    for n, label in ((1, "ZenApp/Release"), (3, "ZenAcceptance/Acceptance")):
        assert "ARCHIVE SUCCEEDED" in lines[n]
        assert label + " 发布预检通过" in lines[n + 1] and "4 个 arm64" in lines[n + 1]


def check_apple(index):
    check_preflight(data(APPLE / "preflight.json"))
    if (APPLE / "final-preflight.json").exists():
        check_preflight(data(APPLE / "final-preflight.json"))
    assert not index["physicaliPhone"] and not index["signedForDistribution"] and not index["submittedToApple"]
    # A complete audit includes failed and superseded runs. It is not a
    # success-rate estimate. Do not let a filtered export silently pass.
    runs = index["runs"]
    assert len(runs) == len({r["actionRun"] for r in runs.values()}) == 52
    assert Counter(r["conclusion"] for r in runs.values()) == {"success": 37, "failure": 15}
    assert sum(bool(r["productDifferencesFromTestVersion"]) for r in runs.values()) == 6
    assert len(index["sourceFiles"]) == 27
    for name, meta in index["runs"].items():
        assert meta["url"] == "https://github.com/JoJoJoinme/ZenPoC/actions/runs/" + str(meta["actionRun"])
        assert len(meta["artifactSHA256"]) == 64 and len(meta["commit"]) == 40
        assert meta["evidenceSHA256"] and set(meta["productDifferencesFromTestVersion"]) <= index["sourceFiles"].keys()
        for file, digest in meta["evidenceSHA256"].items():
            assert sha(APPLE / name / file) == digest, (name, file)
        # The full evidence download also contains nonessential screenshots.
        for file, digest in meta.get("attachmentSHA256", {}).items():
            path = APPLE / name / file
            if path.exists() or (APPLE / "final-preflight.json").exists():
                assert sha(path) == digest, (name, file)
    required = {"expiry-ended-27.0", "expiry-ended-27.2", "expiry-backup-27.2", "expiry-warning-27.2",
                "expiry-ready-27.2"}
    assert required == {key for key in index["runs"] if key.startswith("expiry-")}
    for name in sorted(required):
        check_monitor_store(index, name)
    cold = index["runs"]["expiry-backup-27.2"]
    ready = index["runs"]["expiry-ready-27.2"]
    assert cold["injectedMonitorCleanupSeconds"] > 60 > ready["injectedMonitorCleanupSeconds"] >= 45
    assert index["runs"]["incomplete-ended-27.2"]["stageBeforeTimeout"] == "inspect"
    for channel in ("internal", "release"):
        settings = data(APPLE / "compiler" / f"strict-{channel}.json")
        assert not settings["codeSigning"] and settings["strictConcurrency"] == "complete"
        assert settings["swiftWarningsAsErrors"]
        assert len(settings["binaries"]) == 4 and all(
            x["platform"] == "iOS" and x["arch"] == "arm64" for x in settings["binaries"])
        ui = data(APPLE / ("interface-" + channel) / "interface.json")
        assert ui["passed"] == ui["total"] == 3 and ui["skipped"] == ui["failed"] == 0
        flow = data(APPLE / ("flow-" + channel) / "interface.json")
        assert flow["passed"] == flow["total"] == 1 and not flow["actualScreenTime"]
        assert flow["bundle"].startswith("dev.zenpoc.lab.x") and flow["channel"] == channel
        assert flow["entrySHA256"] == index["sourceFiles"]["App/ZenApp.swift"]
        assert index["runs"]["flow-" + channel]["observations"] == [
            "blocked-Category", "blocked-Web", "cancel-before-commit", "missing-removal-protection",
            "ordinary", "ordinary-revoked", "strict", "strict-relaunch", "strict-revoked",
            "new-choice-required", "resumed-original-end"]
    for name in ("life-27.0", "life-27.2", "max-27.2"):
        pids = index["runs"][name]["appLaunches"]["pids"]
        assert len(set(pids)) == len(pids)
        first = data(APPLE / name / "next-interval.json")
        assert first["registration"] == "notRequested" and first["status"] == "matched"
        validate_windows(dict(first, pid=pids[0]), pids[0])
        if name == "max-27.2":
            continue
        lifecycle = data(APPLE / name / "lifecycle.json")
        events = {e["stage"]: e for e in lifecycle["events"]}
        assert not lifecycle["physicalDeviceReboot"] and len(pids) == 3 and "complete" in events
        assert events["installed"]["sha256"] == events["terminated"]["sha256"]
        assert events["after-terminate"]["sha256"] == events["simulatorBooted"]["sha256"]
        for pid, stage in zip(pids[1:], ["after-terminate", "after-simulator-boot"]):
            path = APPLE / name / ("intervals-" + stage + ".json")
            assert sha(path) == events[stage]["sha256"]
            validate_windows(data(path), pid)
    for name in ("process-primary", "process-warning", "process-backup"):
        replay = data(APPLE / name / "process.json")
        assert not replay["physicalDevice"] and not replay["actualScreenTime"] and not replay["systemWake"]
        events = {e["stage"]: e for e in replay["events"]}
        before, armed = events["before-deadline"], events["begin"]
        assert events["writerTerminated"]["pid"] == armed["pid"]
        assert events["simulatorStopped"]["elapsed"] < events["simulatorBooted"]["elapsed"] < before["elapsed"]
        assert 300 <= armed["deadline"] - armed["start"] < 301
        for event in (armed, before):
            assert event["phase"] == "LOCKED" and event["remaining"] > 0
            assert event["shield"] == "allExcept" and event["denyRemoval"] and event["automaticTime"]
            assert event["deadline"] == armed["deadline"] and event["allow"] == ["First", "Second"]
        trigger = replay["trigger"]
        injected = events["inject-" + trigger]
        assert injected["before"] == "RECOVERING"
        assert injected["started"] - armed["deadline"] >= {"primary": 0, "warning": 15, "backup": 45}[trigger]
        assert injected["pid"] != events["verify-release"]["pid"]
        for event in (injected, events["verify-release"]):
            assert event["phase"] == "UNLOCKED" and event["sessions"] == 0 and event["shield"] == "none"
            assert not event["denyRemoval"] and not event["automaticTime"]
        assert events["passed"]["eventInvokedByHarness"] and not events["passed"]["writerRelaunchedAfterArm"]
    for name, version in (("unapproved-timers", "27.2"), ("unapproved-27.0", "27.0")):
        registration = data(APPLE / name / "register.json")
        assert registration["os"].startswith(f"Version {version} ")
        assert registration["authorizationBefore"] == registration["authorizationAfter"] == "Not Determined"
        assert not registration["events"] and not registration["initial"] and not registration["final"]
        assert len(registration["attempts"]) == 2
        for item in registration["attempts"]:
            assert item["datesMatch"] and not item["returned"] and item["eventCount"] == 0
            assert item["error"] == "unauthorized" and item["errorCode"] == 4
        assert not data(APPLE / name / "stop.json")["final"]
    for version in ("27.0", "27.2"):
        folder = APPLE / ("settings-" + version)
        rows = [data(folder / (stage + ".json")) for stage in ("measure", "restart", "reinstall")]
        assert len({r["id"] for r in rows}) == 1 and len({r["pid"] for r in rows}) == 3
        assert all(r["initialStatus"] == r["finalStatus"] == "Not Determined" and
                   r["stage"] == "finished" and r["os"].startswith(f"Version {version} ") for r in rows)
        assert [r["markerMatches"] for r in rows] == [False, True, False]
        for key in ("denyAppRemoval", "requireAutomaticDateAndTime"):
            assert all(r["before"][key] == "unset" for r in rows)
            assert all(rows[0][k][key] == "true" for k in ("immediate", "sameInstance", "anotherInstance"))
            assert rows[0]["cleared"][key] == "unset"
        trail = data(folder / "settings.json")
        assert not trail["hardware"] and [e["stage"] for e in trail["events"]] == [
            "building", "newSimulator", "measure", "cleared", "restart",
            "uninstalledAfterClear", "reinstall", "controlCompleted"]
        assert not trail["events"][-1]["markerSurvived"] and trail["events"][-1]["containerChanged"]
        menu = APPLE / ("menu-" + version)
        removal = data(menu / "removal.json")
        assert not removal["hardware"] and not removal["authorizationRequested"]
        assert [r["stage"] for r in removal["events"]] == [
            "building", "boot", "testBeforeReboot", "baseline", "request", "stopped", "bootedAgain",
            "testAfterReboot", "reopen", "clear", "observed"]
        expected = {"baseline": ("--", "--"), "request": ("--", "11"), "reopen": ("11", "11"), "clear": ("11", "--")}
        for stage, pair in expected.items():
            trial = data(menu / (stage + ".json"))
            assert trial["os"].startswith(f"Version {version} ") and trial["trial"] == removal["trial"]
            assert trial["authorization"] == "Not Determined" and trial["action"] == stage
            assert (trial["before"], trial["after"]) == pair
            assert trial["marker"] == (stage in {"reopen", "clear"})
        buttons = data(menu / "choices.json")
        assert set(buttons) == {"baseline", "terminated", "afterBoot", "cleared"}
        assert all(item["hittableChoices"] == ["Remove from Home Screen", "Delete App", "Cancel"]
                   for item in buttons.values())
        assert sha(menu / "afterBoot.png") == buttons["afterBoot"]["screenshotSHA256"]
        for kind in ("reinstall", "discard", "category"):
            folder = APPLE / (kind + "-" + version)
            entry = index["runs"][folder.name]
            trial = data(folder / "discard.json")
            assert not trial["appleDevice"] and not trial["authorizationRequested"]
            assert trial["bundle"] == "dev.zenpoc.discard.x" + trial["trial"]
            assert trial["label"] == "Zen" + trial["trial"][:7]
            request = "ZEN_DISCARD observed Recorded request -- 11 new"
            if kind == "category":
                assert trial["sample"] == "dev.zenpoc.sample.x" + trial["trial"]
                assert entry["readbackAfterRequest"] == "all"
                assert entry["changedSampleButton"] == {"before": True, "whileRequested": True, "afterDeletion": True}
                assert sha(folder / "whileRequested.png") == entry["attachmentSHA256"]["whileRequested.png"]
                request += " category=all"
            assert entry["uiObservations"] == [
                request,
                "ZEN_DISCARD confirmed " + trial["label"], "ZEN_DISCARD disappeared " + trial["label"]]
            events = {row["stage"]: row for row in trial["events"]}
            assert events["afterTest"]["exit"] == 0 and not events["afterTest"]["installed"]
            assert events["afterTest"]["time"] < events["reinstalled"]["time"] < events["newLaunch"]["time"]
            result = events["newLaunch"]["record"]
            assert result["trial"] == trial["trial"] and result["authorization"] == "Not Determined"
            assert result["os"].startswith(f"Version {version} ")
            assert not result["groupMarkerAtLaunch"] and not result["marker"]
            assert result["before"] == "11" and result["after"] == "--"
            if kind == "category":
                assert result["categoryBefore"] == "all" and result["categoryAfter"] == "unset"
            if kind in ("reinstall", "category"):
                assert trial["cleanup"] == "model"
                assert result["model"] == {"activeAfter": False, "before": "RECOVERING",
                                            "after": "IDLE", "empty": True, "ready": True}
            else:
                assert not result.get("model")
        name = "denial-final-" + version
        prompt = index["runs"][name]
        assert prompt["conclusion"] == "success" and prompt["simulatorActions"] == ["Don't Allow"]
        assert prompt["disabledAfterDenial"] == ["选择允许的 App", "开始 30 分钟专注"]
        ui = data(APPLE / name / "interface.json")
        assert ui["channel"] == "release" and ui["requestScreenTime"]
        assert ui["bundle"] == "io.github.jojojoinme.zenpoc"
        assert ui["entrySHA256"] == index["sourceFiles"]["App/ZenApp.swift"]
        assert ui["runtime"].endswith("iOS-" + version.replace(".", "-"))
        assert ui["passed"] == ui["total"] == 1 and ui["skipped"] == ui["failed"] == 0
    diag = index["runs"]["diagnostic-passcode"]
    assert diag["simulatorActions"] == ["Continue", "Allow with Passcode"]
    assert diag["observedPasscodeSheet"] == "Enter iPhone Passcode for “Zen 专注”"
    assert data(APPLE / "diagnostic-passcode/interface.json")["failed"] == 1
    prefs = APPLE / "preferences"
    details = data(prefs / "removal.json")
    assert not details["hardware"] and not details["authorizationRequested"]
    assert details["events"][-1]["stage"] == "settingsExamined"
    for stage, pair in (("baseline", ("--", "--")), ("request", ("--", "11")), ("clear", ("11", "--"))):
        trial = data(prefs / (stage + ".json"))
        assert trial["trial"] == details["trial"] and trial["authorization"] == "Not Determined"
        assert (trial["before"], trial["after"]) == pair
    observations = index["runs"]["preferences"]["visibleInSimulator"]
    assert [line for line in observations if " general " in line] == [
        f"ZEN_SETTINGS {step} general pass={i} dateAndTime=false storage=false"
        for step in ("baseline", "requested") for i in range(3)]
    assert index["runs"]["approval"]["simulatorActions"] == ["Continue", "Allow with Passcode"]
    assert data(APPLE / "approval/interface.json")["failed"] == 1
    nonces = set()
    for step, version, mark in (("write", "41", 0), ("update", "42", 0), ("retire", "42", 1), ("recover", "42", 0)):
        observation = data(APPLE / "storage" / (step + ".json"))
        assert observation["version"] == version and observation["flagBytes"] == mark
        assert observation["status"] == "matched" and observation["excludedFromBackup"]
        nonces.add(observation["nonce"])
        if step == "write":
            validate_dates(observation["dates"])
    assert len(nonces) == 1
    path = APPLE / "calendar.csv"
    assert sha(path) == index["calendarSHA256"]
    rows = cases(path)
    assert len({tuple(r[k] for k in ["runtime", "zone", "case", "seconds", "kind"]) for r in rows}) == len(rows) == 2916
    counts = Counter()
    mismatches = Counter()
    for row in rows:
        key = (row["runtime"], row["zone"])
        counts[key] += 1
        assert row["model"] == ("iPhone-Duo" if row["runtime"] == "27.1" else "iPhone-16-Pro")
        assert int(row["warningSeconds"]) == 30
        for suffix in ("Start", "End"):
            assert abs(float(row["requested" + suffix]) - float(row["actual" + suffix])) < 1
        if any(abs(float(row["requested" + s]) - float(row["utcControl" + s])) >= 1 for s in ("Start", "End")):
            mismatches[key] += 1
    expected = {(v, z) for v in ("27.0", "27.1", "27.2") for z in ("GMT", "Asia/Shanghai", "America/New_York")}
    assert counts == {k: 324 for k in expected} and mismatches == {k: 12 for k in expected}


def check_host(info):
    assert info["packaging"] == {"tests": 19, "liveAppleSigning": False}
    assert len(info["sourceSHA256"]) == 8 and len(set(info["eachBuild"]["clockZones"])) == 12
    for tool in ("asan", "tsan", "coverage"):
        assert info[tool]["outcome"] == "pass"
        assert info[tool]["regressionTests"] == info["eachBuild"]["regressionTests"] == 64
        assert info[tool]["concurrentCallbackGroups"] == info["eachBuild"]["competingCallbackGroups"] == 72
    assert info["model"]["extendedCoverage"]["covered"] == 1210
    assert info["model"]["extendedCoverage"]["count"] == 1235
    assert info["realElapsed"]["mockCallbacks"] and info["realElapsed"]["realAppleWakeups"] == 0
    assert info["offline"]["supersededPilot"] == {
        "shellExit": 1, "individualSuccessfulExits": 12, "matchingObservations": 72, "counted": False
    }
    orders = cases(HOST / "access-order.csv")
    expected = {(n, strict, order) for n in MINUTES for strict in (0, 1) for order in PATHS}
    assert len(orders) == 48 and sha(HOST / "access-order.csv") == info["accessOrder"]["sha256"]
    for r in orders:
        key = int(r["minutes"]), int(r["strict"]), r["firstAccess"]
        expected.remove(key)
        _, strict, order = key
        missing = order == "no-denial-observed"
        assert int(r["oldRequestedBeforeDenial"]) == (order in ("monitor-first", "shield-first"))
        assert int(r["denialDelivered"]) == (not missing)
        assert r["phaseOnReturn"] == ("LOCKED" if missing else "INTERRUPTED" if strict else "FAILED_SAFE")
        assert int(r["oldRequestedOnReturn"]) == int(r["oldInLedgerOnReturn"]) == missing
        assert r["endChanged"] == ("0" if strict or missing else "")
    assert not expected
    for key, count in (("admission", 408), ("migrations", 156), ("overlap", 510), ("strict-reboot", 384)):
        path = HOST / (key + ".csv")
        assert sha(path) == info["eachBuild"][key]["sha256"]
        rows = cases(path)
        assert len(rows) == info["eachBuild"][key]["cases"] == count
        if key == "strict-reboot":
            assert all(row["final"] == "UNLOCKED" for row in rows)
            assert Counter(row["after"] for row in rows) == {"LOCKED": 144, "UNLOCKED": 240}
    assert sha(HOST / "model.csv") == info["model"]["sha256"]
    assert data(HOST / "guest/clock.json")["binaries"] == info["releaseExecutables"]
    rows = cases(HOST / "model.csv")
    assert len(rows) == info["model"]["cases"] == 19
    assert Counter(r["operation"] for r in rows) == {"admit": 8, "repair": 8, "rapid": 2, "signals": 1}
    for r in rows:
        prior = r["priorRule"] == "True"
        assert r["result"].startswith("verified-")
        if r["event"] == "revoke":
            strict = r["policy"] == "strict"
            assert r["afterInterruption"] == ("FAILED_SAFE" if not strict else
                                               "INTERRUPTED" if r["operation"] == "repair" else "LOCKED")
            assert r["final"] == ("UNLOCKED" if strict else "FAILED_SAFE")
        elif r["event"] == "cancel":
            assert r["afterInterruption"] == ("LOCKED" if prior else "FAILED_SAFE")
            assert r["final"] == ("UNLOCKED" if prior else "FAILED_SAFE")
    stopped = data(HOST / "suspension.json")
    assert stopped["binaries"]["release"] == info["releaseExecutables"]
    assert sha(HOST / "suspension.json") == info["suspension"]["sha256"]
    assert suspension_table(stopped) == (HOST / "suspension.csv").read_text()
    print("suspension verified 16 real-time controls, 4 still restricted at +60s despite three injected events")
    late = data(HOST / "late.json")
    assert late["binaries"] == stopped["binaries"] and sha(HOST / "late.json") == info["late"]["sha256"]
    assert late_table(late) == (HOST / "late.csv").read_text()
    print("late paths verified 36 deliberate misses, including 12 without a wake through the backup end")
    assert guest_table(HOST / "guest") == (HOST / "guest.csv").read_text()
    print("guest verified 32 offline replays, 2 controlled clock changes and 8 missed wakes")
    assert rollback_table(HOST / "guest", info["releaseExecutables"]) == (HOST / "rollback.csv").read_text()
    print("verified 12 rollback controls separately, including early and late release after a clock change and reboot")
    grid = data(HOST / "grid.json")
    assert len(grid) == 96 and all(
        row["remainingAtEnd"] == row["remainingAtEndPlus60IfNoEarlierCallback"] == 0 for row in grid)
    batch = data(HOST / "offline/batch.json")
    assert batch["complete"] and batch["binaries"] == stopped["binaries"]
    assert len(batch["runs"]) == 24 and sha(HOST / "offline/batch.json") == info["offline"]["batchSHA256"]
    assert batch["csvSHA256"] == sha(HOST / "offline.csv")
    for key, task in batch["runs"].items():
        assert key == f"{task['build']}-{task['mode']}-{task['minutes']}"
        assert task["exit"] == 0 and task["networkChecks"] == 3
        assert task["elapsed"] >= task["minutes"] * 60 + 59
        assert task["cases"] == (7 if task["mode"] == "strict" else 5)
        log = HOST / "offline-logs" / (key + ".log")
        assert sha(log) == task["logSHA256"] and log.read_text().count("Verified ENETUNREACH") == 3
        assert sha(HOST / "offline" / (key + ".json")) == task["observationSHA256"]
    outcomes = []
    for folder in ("timing", "offline"):
        rows = verify_all(HOST / folder)
        missed = sum(r[5] == "LOCKED" for r in rows)
        summary = info["realElapsed" if folder == "timing" else "offline"]
        assert sorted({r[2] for r in rows}) == summary["minutes"] == [5, 16, 30, 60, 90, 120]
        assert len(rows) == summary["killedHosts"] == 144 and summary["reports"] == 24
        assert missed == summary["withoutCallbackStillRestrictedAtOrAfter60Seconds"] == 24
        assert sum(r[7] == "t-plus-61" for r in rows) == 12
        outcomes.append({r[:4]: r[4:6] + r[7:9] for r in rows})
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
        assert stream.getvalue() == (HOST / (folder + ".csv")).read_text()
        print(f"{folder} verified {len(rows)} cases, including {missed} missed wake controls still restricted at +60s or later")
    assert outcomes[0] == outcomes[1]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", action="store_true", help="Also require the checked-out product code to match")
    arguments = parser.parse_args()
    index = data(APPLE / "index.json")
    host = data(HOST / "summary.json")
    assert index["appSourceAt"] == host["revision"]
    for path, digest in host["sourceSHA256"].items():
        assert index["sourceFiles"][path] == digest, path
    if arguments.current:
        for path, digest in index["sourceFiles"].items():
            assert sha(ROOT / path) == digest, path
    check_apple(index)
    check_host(host)
    print("Archived simulator and host records agree. Physical iPhone and distribution signing remain separate.")
