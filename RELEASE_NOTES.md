# Release notes — v0.1.0

First public release. 2026-12-14

## What it does

Reads `DiagnosticMessagesHistory.plist` and reports whether macOS recorded a
**completed diagnostics submission while the "Share Mac Analytics" switch said
off** — with the record's age, the running diagnostics/analytics processes, and
crash-report counts around the submission window.

## Why now

A report on a 136-point Hacker News thread (December 2026) describes the same
contradiction on macOS: `SubmitDiagInfo` active and submission timestamps written
while every analytics switch is off, with no UI showing either fact. It is
reproducible read-only, so the useful artifact is a measuring tool rather than
another firewall recommendation.

## Verdicts

- `CONTRADICTION_RECENT` — off switch plus a submission recorded inside the
  window (default 7 days), confidence `medium`
- `CONTRADICTION_STALE` — same, but the record is older, confidence `low`
- `SETTINGS_ON` — submission enabled, record expected
- `CONSISTENT_NO_RECORD` — off switch, no submission record
- `UNKNOWN_SETTING` — plist missing/unreadable/key absent; never reported as clean

## Install / run

```bash
git clone https://github.com/00xmorty/analyticsproof.git
cd analyticsproof && ./analyticsproof.py --json
```

## Verification at release time

- `python3 -m unittest discover -s tests -v` → 17/17 passing on macOS 26.6.2,
  Python 3.9.6 and 3.13
- live read-only run on the author's Mac → exit `2` with `CONTRADICTION_RECENT`
  (submission recorded 2026-12-14T13:14:59Z while `AutoSubmit=false`)
- CI: GitHub Actions, macOS 3.13 + Ubuntu 3.13 and 3.11 (3.9.6 floor verified locally)

## Limits

Timestamps are not causes: a manual "Share with Apple" creates the same record.
No network capture, no payload inspection, no per-app permission reading. The
tool cannot prove an upload left the machine.

## Safety

Read-only, no sudo, no writes, no network, no telemetry. Crash-report filenames
are counted but never printed.
