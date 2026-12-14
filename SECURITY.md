# Security

## Scope

`analyticsproof` (QuietProof) is a read-only diagnostic. It:

- reads `/Library/Application Support/CrashReporter/DiagnosticMessagesHistory.plist`
  with `plistlib` (read-only file open),
- lists processes via `ps -Ao pid=,comm=`,
- counts files in `/Library/Logs/DiagnosticReports` and
  `~/Library/Logs/DiagnosticReports` with `os.scandir`.

It does not:

- write to any plist, preference domain, TCC database or System Settings value
- call `tccutil`, `sudo`, `launchctl`, `killall` or `log config`
- open sockets, make network requests, or send telemetry
- run as root or request elevated privileges
- read crash-report *contents*

## Data it prints

`AutoSubmit` / `ThirdPartyDataSubmit` booleans, submission and cleanup
timestamps, process names with PIDs, and crash-report **counts**. No username,
hostname, serial number, file path, crash-report filename or document name.

A JSON report therefore describes machine-level submission history. Treat
reports as machine-local data; read before sharing publicly.

## Reporting a vulnerability

Open a private security advisory on this repository
(https://github.com/00xmorty/analyticsproof/security/advisories/new) rather than a
public issue. Include the macOS version, the exact command, and observed vs
expected behaviour. Never attach a plist or report from someone else's machine.

## Intentional design constraints

- Unknown state is reported as `NOT_MEASURED` / `UNKNOWN_SETTING`, never as clean.
- A missing plist is not evidence that analytics is off; it is evidence that the
  tool could not measure.
- Crash-report filenames are deliberately withheld because they embed host and
  app names; only counts are emitted.
- The tool never disables, blocks or bypasses an Apple service, and never advises
  doing so. Blocking submission paths can silently break crash reporting.
- No interpretation of *who* triggered a submission is attempted. The record
  contains a timestamp, not a cause.
