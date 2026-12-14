# QuietProof

[![CI](https://github.com/00xmorty/analyticsproof/actions/workflows/ci.yml/badge.svg)](https://github.com/00xmorty/analyticsproof/actions/workflows/ci.yml)

Read a Mac's own diagnostics submission history and check one narrow thing:

> The "Share Mac Analytics" switch says **OFF**. Does the system's history still
> contain a **completed submission**, and how old is it?

One file. Python 3 standard library. No sudo, no writes, no network, no telemetry.

## Why this exists

On macOS the Analytics & Improvements panel can show every switch off while
`SubmitDiagInfo` still runs and `DiagnosticMessagesHistory.plist` still records
`LastFullSubmissionSuccess`. Jeff Johnson documented the observation in December
2026 after noticing the process in Little Snitch — macOS surfaces that activity
in no UI at all.

This is reproducible without any third-party tool. On the host this tool was
written on (macOS 26.6.2, build 25G83), with both switches off:

```
$ plutil -p "/Library/Application Support/CrashReporter/DiagnosticMessagesHistory.plist"
{
  "AutoSubmit" => false
  "ThirdPartyDataSubmit" => false
  "LastCleanupCalled" => 2026-12-14 01:04:53 +0000
  "LastFullSubmissionCalled" => 2026-12-14 13:14:58 +0000
  "LastFullSubmissionSuccess" => 2026-12-14 13:14:59 +0000
}
```

A switch that says off, next to a record that says a submission completed. There
is no built-in way to read that pair and decide what it means. Firewall tools
show you *connections*; they do not show you *which setting failed to hold*.

QuietProof prints the setting, the record, the age, and the uncertainty — and
stops there. It is a measurement, not an accusation.

## Install

```bash
git clone https://github.com/00xmorty/analyticsproof.git
cd analyticsproof
./analyticsproof.py
```

or without cloning:

```bash
curl -fsSLO https://raw.githubusercontent.com/00xmorty/analyticsproof/main/analyticsproof.py
chmod +x analyticsproof.py
./analyticsproof.py
```

Python 3.9+ (uses `plistlib`, `os.scandir`, `datetime.timezone`). No packages.

## Usage

```bash
./analyticsproof.py                                  # human report
./analyticsproof.py --json                           # machine-readable
./analyticsproof.py --max-age-days 2                 # tighter "recent" window
./analyticsproof.py --window-hours 72                # wider crash-report window
./analyticsproof.py --input exported.plist           # audit an exported plist offline
./analyticsproof.py --now 2026-12-14T20:00:00Z       # freeze the clock (tests)
```

### Real output on macOS 26.6.2 (this project's test host)

```
QuietProof — did this Mac submit diagnostics while the setting said off?
Host: macOS 26.6.2   Mode: live   Checked: 2026-12-14T19:31:24Z

SETTING   Share Mac Analytics (AutoSubmit)          = OFF
SETTING   Share with app developers (ThirdParty)   = OFF
VERDICT   CONTRADICTION_RECENT   (confidence: medium)
          Settings are off, yet a completed submission is recorded recently.

RECORD    LastFullSubmissionCalled   2026-12-14T13:14:58Z
RECORD    LastFullSubmissionSuccess  2026-12-14T13:14:59Z
RECORD    LastCleanupCalled          2026-12-14T01:04:53Z
AGE       last submission anchor is 6.3 h old

DAEMONS   running: SubmitDiagInfo(3700), osanalyticshelper(865), ReportCrash(11370), analyticsd(714), wifianalyticsd(857), audioanalyticsd(868), inputanalyticsd(1212), geoanalyticsd(10630), diagnosticservicesd(36322)
DAEMONS   not running: Rapportd
          running ≠ uploaded — this is context, not proof

CRASHES   24 report file(s) on disk; 1 within ±24h of the submission anchor
          filenames withheld (they embed host and app names)

WHAT THIS CANNOT TELL YOU
  - The history plist stores timestamps, not the trigger. A manual send (Console, Feedback Assistant, 'Share with Apple' on a crash dialog) produces the same record as an automatic one.
  - A running SubmitDiagInfo/analyticsd process means the subsystem is loaded, not that a payload was uploaded.
  - Crash-report files on disk are counted, never named: their filenames embed the host name and app names.

NOT MEASURED: network traffic (this tool opens no sockets; use a firewall if you need proof); payload contents; per-app analytics permissions (separate from the global switch)
```

## Verdicts

| Verdict | Meaning |
|---|---|
| `CONTRADICTION_RECENT` | `AutoSubmit` is off, and a submission completed within `--max-age-days` (default 7). The interesting case. |
| `CONTRADICTION_STALE` | Same, but the record is older than the window. Reported as a weak signal, not a live finding. |
| `SETTINGS_ON` | Submission is enabled; a record is expected. Not a problem statement. |
| `CONSISTENT_NO_RECORD` | Switch off and no submission record exists. |
| `UNKNOWN_SETTING` | The plist is missing, unreadable, or has no `AutoSubmit` key. Never reported as "clean". |

Confidence is `medium` for a recent record and `low` for a stale one. It is never
`high`: the plist does not record who caused the write.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Measured, no contradiction |
| `2` | Measured, a submission record contradicts the off switch (recent or stale) |
| `3` | `NOT_MEASURED` — plist missing/unreadable, or `AutoSubmit` absent |
| `4` | Usage error (bad flag, unreadable `--input`, non-ISO `--now`) |

Script it: `./analyticsproof.py --json > /dev/null || [ $? -ne 2 ] || echo "submission recorded while off"`.

## What it reads

| Source | Data | Read with |
|---|---|---|
| `/Library/Application Support/CrashReporter/DiagnosticMessagesHistory.plist` | `AutoSubmit`, `ThirdPartyDataSubmit`, `AutoSubmitVersion`, `LastFullSubmissionCalled`, `LastFullSubmissionSuccess`, `LastCleanupCalled` | `plistlib`, read-only |
| `ps -Ao pid=,comm=` | which diagnostics/analytics processes are running | read-only process listing |
| `/Library/Logs/DiagnosticReports` and `~/Library/Logs/DiagnosticReports` | crash-report **counts** on disk and inside the window | `os.scandir`, read-only |

Nothing else. No `log show`, no `defaults write`, no network, no `sudo`.

## Safety

- Read-only: no writes to any plist, preference domain, TCC database or setting.
- No `sudo`, no `tccutil`, no `launchctl`, no `killall`, no SIP interaction.
- No sockets, no telemetry, no upload, no analytics of any kind.
- Crash-report filenames are counted, never printed — they contain your host name
  and app names.
- The report contains no username, hostname, serial number or file path.
- It cannot "fix" anything, and it does not tell you to disable Apple services.
  Turning off a submission path can break crash reporting you may want.

## Limitations (read before quoting a verdict)

- The plist records **timestamps, not causes**. Apple's own "Share with Apple"
  button in a crash dialog, Console, or Feedback Assistant writes the same record
  as an automatic submission. A recent timestamp is a *trigger for
  investigation*, not proof of an automatic upload.
- `LastFullSubmissionCalled` without `LastFullSubmissionSuccess` means a
  submission was attempted; the tool treats it as the anchor but reports the
  missing success explicitly.
- The key set differs across macOS versions. Missing keys are reported as absent,
  never inferred.
- A reading taken while `SubmitDiagInfo` is mid-run may show `Called` and not yet
  `Success`. Re-run before drawing a conclusion.
- Process names are matched exactly against a fixed list. New or renamed daemons
  on future macOS versions will show as "not running" rather than being guessed.
- On non-macOS hosts everything is `NOT_MEASURED` — by design, so CI can prove
  the tool never invents a clean result.

## Tests

```bash
python3 -m unittest discover -s tests -v   # 17 fixture-based tests
```

Fixtures are synthetic plists under `tests/fixtures/` (settings off + recent
record, stale record, no record, settings on, third-party-only, corrupt). CI runs
the suite on macOS 3.13 and Ubuntu 3.13/3.11 plus a live read-only run on macOS,
and asserts that non-macOS hosts report `UNKNOWN_SETTING` instead of a clean result.

## License

MIT — see [LICENSE](LICENSE).
