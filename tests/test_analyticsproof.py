#!/usr/bin/env python3
"""Fixture-based tests for analyticsproof (QuietProof).

No live system state is required: every case uses a synthetic plist and a fixed
`--now`, so the suite is deterministic on macOS and Linux alike.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import plistlib
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import analyticsproof as qp  # noqa: E402

SCRIPT = os.path.join(ROOT, "analyticsproof.py")
FIXTURES = os.path.join(HERE, "fixtures")
NOW = "2026-12-14T20:00:00Z"


def fixture(name):
    return os.path.join(FIXTURES, name)


def run(*args):
    proc = subprocess.run(
        [sys.executable, SCRIPT, *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


class VerdictTests(unittest.TestCase):
    def test_recent_conflict_is_reported_with_exit_2(self):
        code, out, _ = run("--input", fixture("settings-off-recent.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertEqual(code, qp.EXIT_CONTRADICTION)
        self.assertEqual(report["verdict"], "CONTRADICTION_RECENT")
        self.assertEqual(report["confidence"], "medium")
        self.assertFalse(report["settings"]["auto_submit"])
        self.assertEqual(report["records"]["last_full_submission_success"], "2026-12-14T13:14:59Z")

    def test_stale_record_keeps_low_confidence(self):
        code, out, _ = run("--input", fixture("settings-off-stale.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertEqual(code, qp.EXIT_CONTRADICTION)
        self.assertEqual(report["verdict"], "CONTRADICTION_STALE")
        self.assertEqual(report["confidence"], "low")
        self.assertGreater(report["age_hours"], 24 * 7)

    def test_max_age_days_boundary_moves_the_verdict(self):
        # 43 days old: stale at the default 7 days, recent with --max-age-days 60
        args = ("--input", fixture("settings-off-stale.plist"), "--now", NOW, "--json")
        _, out, _ = run(*args, "--max-age-days", "60")
        self.assertEqual(json.loads(out)["verdict"], "CONTRADICTION_RECENT")
        _, out, _ = run(*args, "--max-age-days", "7")
        self.assertEqual(json.loads(out)["verdict"], "CONTRADICTION_STALE")

    def test_settings_on_is_not_a_contradiction(self):
        code, out, _ = run("--input", fixture("settings-on.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertEqual(code, qp.EXIT_OK)
        self.assertEqual(report["verdict"], "SETTINGS_ON")
        self.assertIsNone(report["age_hours"])

    def test_no_submission_record_is_consistent(self):
        code, out, _ = run("--input", fixture("settings-off-no-record.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertEqual(code, qp.EXIT_OK)
        self.assertEqual(report["verdict"], "CONSISTENT_NO_RECORD")

    def test_third_party_on_alone_does_not_flip_auto_submit(self):
        code, out, _ = run("--input", fixture("third-party-on-only.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertFalse(report["settings"]["auto_submit"])
        self.assertEqual(report["verdict"], "CONTRADICTION_RECENT")
        self.assertEqual(code, qp.EXIT_CONTRADICTION)

    def test_called_without_success_still_counts_as_anchor(self):
        code, out, _ = run("--input", fixture("called-only.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertEqual(code, qp.EXIT_CONTRADICTION)
        self.assertIsNone(report["records"]["last_full_submission_success"])
        self.assertEqual(report["records"]["last_full_submission_called"], "2026-12-14T13:14:58Z")


class FailureModeTests(unittest.TestCase):
    def test_corrupt_plist_is_not_measured_not_clean(self):
        code, out, err = run("--input", fixture("corrupt.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        self.assertEqual(code, qp.EXIT_NOT_MEASURED)
        self.assertEqual(report["verdict"], "UNKNOWN_SETTING")
        self.assertIn("unreadable", report["source_error"])
        self.assertEqual(err, "")

    def test_missing_live_plist_is_not_measured(self):
        # collect() against a path that does not exist must not claim "clean".
        report = qp.collect(
            "/nonexistent/DiagnosticMessagesHistory.plist",
            window_hours=24,
            max_age_days=7,
            now=datetime(2026, 12, 14, 20, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(report["verdict"], "UNKNOWN_SETTING")
        self.assertIn("not found", report["source_error"])
        self.assertIsNone(report["settings"]["auto_submit"])

    def test_missing_input_file_is_a_usage_error(self):
        code, _, err = run("--input", fixture("nope.plist"), "--now", NOW)
        self.assertEqual(code, qp.EXIT_USAGE)
        self.assertIn("does not exist", err)

    def test_bad_now_override_is_a_usage_error(self):
        code, _, err = run("--input", fixture("settings-on.plist"), "--now", "yesterday")
        self.assertEqual(code, qp.EXIT_USAGE)
        self.assertIn("ISO-8601", err)

    def test_negative_window_is_a_usage_error(self):
        code, _, _ = run("--input", fixture("settings-on.plist"), "--window-hours", "-2")
        self.assertEqual(code, qp.EXIT_USAGE)


class CrashWindowTests(unittest.TestCase):
    def test_counts_only_files_inside_the_window(self):
        anchor = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            def touch(name, when):
                path = os.path.join(tmp, name)
                with open(path, "w") as fh:
                    fh.write("x")
                ts = when.timestamp()
                os.utime(path, (ts, ts))

            touch("inside.ips", datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc))
            touch("old.ips", datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc))
            touch("edge_late.ips", datetime(2026, 12, 14, 13, 30, tzinfo=timezone.utc))
            os.mkdir(os.path.join(tmp, "a-directory"))

            original = qp.CRASH_DIRS
            qp.CRASH_DIRS = (tmp, "/definitely/not/here")
            try:
                result = qp.count_crashes(anchor, window_hours=24)
            finally:
                qp.CRASH_DIRS = original

        self.assertTrue(result["measured"])
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["in_window"], 2)
        self.assertEqual(result["dirs_readable"], 1)

    def test_no_readable_directory_is_not_measured(self):
        original = qp.CRASH_DIRS
        qp.CRASH_DIRS = ("/definitely/not/here",)
        try:
            result = qp.count_crashes(datetime(2026, 12, 14, tzinfo=timezone.utc), 24)
        finally:
            qp.CRASH_DIRS = original
        self.assertFalse(result["measured"])
        self.assertIsNone(result["total"])


class PrivacyAndOutputTests(unittest.TestCase):
    def test_human_output_withholds_filenames_and_paths(self):
        code, out, _ = run("--input", fixture("settings-off-recent.plist"), "--now", NOW)
        self.assertEqual(code, qp.EXIT_CONTRADICTION)
        self.assertNotIn(".ips", out)
        self.assertNotIn(os.path.expanduser("~"), out)
        self.assertIn("CONTRADICTION_RECENT", out)
        # The crash-report block must be either honestly measured (and then
        # filename-free) or honestly declared absent. Never silently clean.
        self.assertTrue(
            "filenames withheld" in out or "CRASHES   NOT_MEASURED" in out,
            out,
        )

    def test_json_carries_the_honesty_fields(self):
        _, out, _ = run("--input", fixture("settings-off-recent.plist"), "--now", NOW, "--json")
        report = json.loads(out)
        for key in (
            "tool",
            "version",
            "checked_at",
            "settings",
            "records",
            "daemons",
            "crash_reports",
            "verdict",
            "confidence",
            "caveats",
            "not_measured",
        ):
            self.assertIn(key, report)
        self.assertTrue(any("not the trigger" in c for c in report["caveats"]))
        self.assertTrue(any("network" in n for n in report["not_measured"]))

    def test_live_mode_runs_readonly_and_exits_with_a_documented_code(self):
        code, out, err = run("--json")
        self.assertIn(code, {qp.EXIT_OK, qp.EXIT_CONTRADICTION, qp.EXIT_NOT_MEASURED})
        json.loads(out)
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
