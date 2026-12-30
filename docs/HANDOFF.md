# F00 Handoff

## Purpose

This handoff records the state delivered by DJ-F00-004 so the owner can review
and approve the transition from foundation work to future implementation. The
branch is intentionally limited to documentation and CI tool installation.

## Completed

- Reconciled the roadmap with the master plan:
  - F00 audit and foundation
  - F01 dual audio domain/application engine, PipeWire adapter, and routing
  - F02 latency and volume
  - F03 AirPlay
  - F04 Bluetooth audio input evaluation
  - F05 REST/WebSocket API
  - F06 web/PWA
  - F07 offline, QR, and local-network operation
  - F08 automatic calibration
  - F09 secure online deployment evaluation, only with authorization
  - F10 Linux packaging and distribution
- Consolidated DJ-F00-003's substitute-device evidence in
  `docs/PROJECT_STATUS.md`.
- Distinguished observed transport behavior from claims that remain unproven.
- Changed CI to install the exact versions already pinned in
  `requirements-dev.txt`.

## F10 boundary

F10 is future packaging work. It includes an executable named
`dual-jbl-sound`, a Debian/Ubuntu `.deb` installer, an icon, a `.desktop`
launcher available to the local desktop panel, and installation, upgrade,
uninstallation, and offline tests without manually invoking Python. PyInstaller
or another packager must be evaluated when F10 begins. The resulting package
must document PipeWire, WirePlumber, and BlueZ system dependencies. Nothing in
F10 is implemented by this handoff.

## Validation performed for this change

- Git base refreshed from `origin/dev` at `23e987d`.
- `git diff --check` passed.
- Local pytest and Ruff were attempted through `.venv`; pytest was unavailable
  (`No module named pytest`) and `.venv/bin/ruff` was absent. No global package
  installation or system change was made.
- The physical JBL devices were not available, so their compatibility remains
  pending.

## Owner next action

Review this closure branch and its evidence. If approved, Cristian performs the
push, pull request, review, and merge into `dev`. F01 must not start as part of
this handoff.
