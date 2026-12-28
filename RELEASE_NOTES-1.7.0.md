# Harnessie 1.7.0

Release candidate. Publication and hosted verification of the candidate assistant guide are pending.

## What changed

- Use `--observe` with `harnessie run` or `harnessie resume` to write a cited JSON and Markdown summary when the workflow returns. Observation is opt-in and makes no model calls. It appends no events and leaves the workflow result and exit status unchanged. A refusal recorded before a phase starts is reported as a halt. See [automatic observation](OBSERVER.md#automatic-observation-on-run-and-resume).
- Workflow shell commands and gate checks run with `runs/` hidden. With containment enabled, `.boundary/` is also hidden. Harnessie blocks the command if it cannot establish the requested read confinement. Seatbelt profile generation supports non-ASCII paths, and simple parent-directory shell arguments are rejected more consistently. See [the confinement evidence](audits/run-record-read-confinement-2026-12-24.md).
- Unicode line separators inside JSON strings remain part of their journal records. This fixes replay, observation, audit, reporting, and export for affected records. Existing journal files can be read without migration.
- New mock projects point operators to the offline baseline and explain why a mock workflow can halt without taking action. The identifier parser follows the vendored HardGuard25 1.4.0 parsing and error contract.

## Compatibility and availability

A workflow check that intentionally reads from the project's `runs/` directory will now be blocked. Keep check inputs in the permitted workspace. Offline observation and its version 1 narrative format remain available, and the comparison interface remains experimental.

[Core 1.6.0](audits/release-1.6.0.md) remains the published release and the version distributed by Homebrew and Verify Action v0.2.5. Engine wrappers have a separate release train.
