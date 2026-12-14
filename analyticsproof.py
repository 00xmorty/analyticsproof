#!/usr/bin/env python3
"""QuietProof — check whether this Mac recorded a diagnostics submission while
the "Share Mac Analytics" setting said OFF.

Read-only. No sudo, no writes, no network, no telemetry.

The question this answers is narrow and honest:

    The setting says analytics is off. Does the system's own submission
    history still contain a completed submission, and how old is it?

It does NOT prove who triggered the submission, which data left the machine, or
that Apple received anything. See "What this cannot tell you" in the README.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import platform
import subprocess
import sys
from datetime import datetime, timedelta, timezone

VERSION = "0.1.0"

DEFAULT_HISTORY = "/Library/Application Support/CrashReporter/DiagnosticMessagesHistory.plist"
CRASH_DIRS = (
    "/Library/Logs/DiagnosticReports",
    os.path.expanduser("~/Library/Logs/DiagnosticReports"),
)

# Processes observed in the diagnostics/analytics family. A running process is
# reported as context only: it is NOT evidence that anything was uploaded.
SUBMITTERS = ("SubmitDiagInfo", "osanalyticshelper", "ReportCrash")
ANALYTICS_DAEMONS = (
    "analyticsd",
    "wifianalyticsd",
    "audioanalyticsd",
    "inputanalyticsd",
    "geoanalyticsd",
    "diagnosticservicesd",
    "Rapportd",
)

EXIT_OK = 0
EXIT_CONTRADICTION = 2
EXIT_NOT_MEASURED = 3
EXIT_USAGE = 4

VERDICT_TEXT = {
    "SETTINGS_ON": "Analytics submission is enabled. A submission record is expected.",
    "CONSISTENT_NO_RECORD": "Settings are off and no submission record exists. Nothing contradicts the switch.",
    "CONTRADICTION_RECENT": "Settings are off, yet a completed submission is recorded recently.",
    "CONTRADICTION_STALE": "Settings are off; the last completed submission is old, so the signal is weak.",
    "UNKNOWN_SETTING": "The AutoSubmit key could not be read, so no verdict is possible.",
}

CAVEATS = (
    "The history plist stores timestamps, not the trigger. A manual send "
    "(Console, Feedback Assistant, 'Share with Apple' on a crash dialog) produces "
    "the same record as an automatic one.",
    "A running SubmitDiagInfo/analyticsd process means the subsystem is loaded, "
    "not that a payload was uploaded.",
    "Crash-report files on disk are counted, never named: their filenames embed "
    "the host name and app names.",
)

NOT_MEASURED = (
    "network traffic (this tool opens no sockets; use a firewall if you need proof)",
    "payload contents",
    "per-app analytics permissions (separate from the global switch)",
)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def as_utc(value) -> datetime | None:
    """plist dates are naive UTC; normalise to aware UTC."""
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def parse_now(text: str | None) -> datetime:
    if not text:
        return datetime.now(timezone.utc)
    raw = text.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(raw)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def read_history(path: str) -> dict:
    with open(path, "rb") as fh:
        data = plistlib.load(fh)
    if not isinstance(data, dict):
        raise ValueError("plist root is not a dictionary")
    return data


def list_processes() -> dict[str, int] | None:
    """Map process name -> pid using ps (read-only). None if ps failed."""
    try:
        out = subprocess.run(
            ["ps", "-Ao", "pid=,comm="],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    found: dict[str, int] = {}
    for line in out.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        pid_text, comm = parts
        name = os.path.basename(comm.strip())
        try:
            found[name] = int(pid_text)
        except ValueError:
            continue
    return found


def count_crashes(anchor: datetime, window_hours: int) -> dict:
    """Count crash/diag files on disk and inside the submission window."""
    start = anchor - timedelta(hours=window_hours)
    end = anchor + timedelta(hours=1)
    total = 0
    in_window = 0
    readable_dirs = 0
    for directory in CRASH_DIRS:
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        readable_dirs += 1
        for entry in entries:
            try:
                if not entry.is_file():
                    continue
                stat = entry.stat()
            except OSError:
                continue
            total += 1
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            if start <= mtime <= end:
                in_window += 1
    return {
        "measured": readable_dirs > 0,
        "dirs_readable": readable_dirs,
        "window_hours": window_hours,
        "total": total if readable_dirs else None,
        "in_window": in_window if readable_dirs else None,
    }


def evaluate(settings: dict, records: dict, now: datetime, max_age_days: int) -> dict:
    auto_submit = settings.get("auto_submit")
    third_party = settings.get("third_party_submit")

    last_called = records.get("last_full_submission_called")
    last_success = records.get("last_full_submission_success")
    anchor = last_success or last_called

    if auto_submit is None:
        return {"verdict": "UNKNOWN_SETTING", "confidence": "none", "age_hours": None}

    # AutoSubmit is the switch behind "Share Mac Analytics". ThirdPartyDataSubmit
    # is a separate switch and is reported separately rather than folded in.
    settings_off = auto_submit is False
    third_party_on = third_party is True

    if not settings_off:
        return {"verdict": "SETTINGS_ON", "confidence": "n/a", "age_hours": None}

    if anchor is None:
        return {"verdict": "CONSISTENT_NO_RECORD", "confidence": "n/a", "age_hours": None}

    age = now - anchor
    age_hours = round(age.total_seconds() / 3600.0, 1)
    verdict = "CONTRADICTION_RECENT" if age <= timedelta(days=max_age_days) else "CONTRADICTION_STALE"
    confidence = "medium" if verdict == "CONTRADICTION_RECENT" else "low"
    return {
        "verdict": verdict,
        "confidence": confidence,
        "age_hours": age_hours,
        "third_party_conflict": third_party_on,
        "completed": last_success is not None,
    }


def collect(history_path: str, window_hours: int, max_age_days: int, now: datetime) -> dict:
    source_error = None
    raw: dict = {}
    try:
        raw = read_history(history_path)
    except FileNotFoundError:
        source_error = f"history plist not found: {history_path}"
    except (OSError, ValueError, plistlib.InvalidFileException) as exc:
        source_error = f"history plist unreadable: {exc.__class__.__name__}: {exc}"

    settings = {
        "auto_submit": raw.get("AutoSubmit") if isinstance(raw.get("AutoSubmit"), bool) else None,
        "third_party_submit": raw.get("ThirdPartyDataSubmit")
        if isinstance(raw.get("ThirdPartyDataSubmit"), bool)
        else None,
        "auto_submit_version": raw.get("AutoSubmitVersion"),
        "source": history_path,
        "readable": source_error is None,
    }
    records = {
        "last_full_submission_called": as_utc(raw.get("LastFullSubmissionCalled")),
        "last_full_submission_success": as_utc(raw.get("LastFullSubmissionSuccess")),
        "last_cleanup_called": as_utc(raw.get("LastCleanupCalled")),
    }

    if source_error:
        verdict = {"verdict": "UNKNOWN_SETTING", "confidence": "none", "age_hours": None}
    else:
        verdict = evaluate(settings, records, now, max_age_days)

    processes = list_processes()
    daemons = {"measured": processes is not None, "running": [], "not_running": []}
    if processes is not None:
        for name in SUBMITTERS + ANALYTICS_DAEMONS:
            if name in processes:
                daemons["running"].append({"name": name, "pid": processes[name]})
            else:
                daemons["not_running"].append(name)

    anchor = records["last_full_submission_success"] or records["last_full_submission_called"]
    crashes = count_crashes(anchor or now, window_hours)

    os_version = platform.mac_ver()[0] or None

    return {
        "tool": "analyticsproof",
        "name": "QuietProof",
        "version": VERSION,
        "checked_at": iso(now),
        "os": os_version,
        "settings": settings,
        "records": {k: iso(v) for k, v in records.items()},
        "daemons": daemons,
        "crash_reports": crashes,
        "verdict": verdict["verdict"],
        "confidence": verdict["confidence"],
        "age_hours": verdict["age_hours"],
        "source_error": source_error,
        "caveats": list(CAVEATS),
        "not_measured": list(NOT_MEASURED),
    }


def flag(value) -> str:
    if value is True:
        return "ON"
    if value is False:
        return "OFF"
    return "UNKNOWN"


def render(report: dict, mode: str) -> str:
    lines = []
    lines.append("QuietProof — did this Mac submit diagnostics while the setting said off?")
    host = f"macOS {report['os']}" if report["os"] else "non-macOS host"
    lines.append(f"Host: {host}   Mode: {mode}   Checked: {report['checked_at']}")
    lines.append("")

    s = report["settings"]
    lines.append(f"SETTING   Share Mac Analytics (AutoSubmit)          = {flag(s['auto_submit'])}")
    lines.append(f"SETTING   Share with app developers (ThirdParty)   = {flag(s['third_party_submit'])}")
    lines.append(f"VERDICT   {report['verdict']}   (confidence: {report['confidence']})")
    lines.append(f"          {VERDICT_TEXT.get(report['verdict'], '')}")
    lines.append("")

    r = report["records"]
    lines.append(f"RECORD    LastFullSubmissionCalled   {r['last_full_submission_called'] or 'absent'}")
    lines.append(f"RECORD    LastFullSubmissionSuccess  {r['last_full_submission_success'] or 'absent'}")
    lines.append(f"RECORD    LastCleanupCalled          {r['last_cleanup_called'] or 'absent'}")
    if report["age_hours"] is not None:
        lines.append(f"AGE       last submission anchor is {report['age_hours']} h old")
    if report["source_error"]:
        lines.append(f"ERROR     {report['source_error']}")
        lines.append("          (the plist is group-readable; this tool never asks for sudo)")
    lines.append("")

    d = report["daemons"]
    if d["measured"]:
        running = ", ".join(f"{x['name']}({x['pid']})" for x in d["running"]) or "none"
        lines.append(f"DAEMONS   running: {running}")
        if d["not_running"]:
            lines.append(f"DAEMONS   not running: {', '.join(d['not_running'])}")
        lines.append("          running ≠ uploaded — this is context, not proof")
    else:
        lines.append("DAEMONS   NOT_MEASURED (ps unavailable on this host)")
    lines.append("")

    c = report["crash_reports"]
    if c["measured"]:
        lines.append(
            f"CRASHES   {c['total']} report file(s) on disk; "
            f"{c['in_window']} within ±{c['window_hours']}h of the submission anchor"
        )
        lines.append("          filenames withheld (they embed host and app names)")
    else:
        lines.append("CRASHES   NOT_MEASURED (no DiagnosticReports directory on this host)")
    lines.append("")

    lines.append("WHAT THIS CANNOT TELL YOU")
    for item in report["caveats"]:
        lines.append(f"  - {item}")
    lines.append("")
    lines.append("NOT MEASURED: " + "; ".join(report["not_measured"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="analyticsproof",
        description="Read-only check: does macOS record a diagnostics submission while analytics is set to OFF?",
        epilog="Exit codes: 0 consistent, 2 contradiction recorded, 3 not measured, 4 usage error.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--input",
        metavar="PLIST",
        help="read an exported DiagnosticMessagesHistory.plist instead of the live system one",
    )
    parser.add_argument(
        "--window-hours",
        type=int,
        default=24,
        help="crash-report window around the submission anchor (default 24)",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=7,
        help="a submission record older than this is reported as a stale signal (default 7)",
    )
    parser.add_argument(
        "--now",
        metavar="ISO8601",
        help="override 'now' for reproducible tests (default: real UTC clock)",
    )
    args = parser.parse_args(argv)

    if args.window_hours < 0 or args.max_age_days < 0:
        print("analyticsproof: --window-hours and --max-age-days must be >= 0", file=sys.stderr)
        return EXIT_USAGE

    try:
        now = parse_now(args.now)
    except ValueError:
        print(f"analyticsproof: --now is not ISO-8601: {args.now!r}", file=sys.stderr)
        return EXIT_USAGE

    history = args.input or DEFAULT_HISTORY
    if args.input and not os.path.exists(args.input):
        print(f"analyticsproof: --input file does not exist: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    report = collect(history, args.window_hours, args.max_age_days, now)
    mode = "input" if args.input else "live"

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render(report, mode))

    verdict = report["verdict"]
    if verdict == "CONTRADICTION_RECENT":
        return EXIT_CONTRADICTION
    if verdict == "CONTRADICTION_STALE":
        return EXIT_CONTRADICTION
    if verdict == "UNKNOWN_SETTING":
        return EXIT_NOT_MEASURED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
