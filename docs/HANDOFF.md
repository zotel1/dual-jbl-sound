# F00 Handoff

## Purpose

This handoff records the transition from integrated F00 foundation work to
DJ-F01-001. The current branch is limited to pure domain/application contracts,
fake-adapter tests, and status documentation; it does not implement PipeWire.

## Completed in F00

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

## DJ-F01-001 contract

- `AudioOutput` carries an opaque runtime identity, display name, and metadata.
- `RouteRequest` requires exactly two distinct outputs and supports `mono` and
  `lr`; it does not define sample mixing or downmixing.
- `AudioAdapter` discovers outputs and owns start, status, and stop operations
  through an opaque route handle.
- `AudioEngineService` resolves and validates targets before starting and wraps
  adapter lifecycle failures without simulating success.

The contract is pending review. Real PipeWire integration and hardware evidence
are future work.

## F10 boundary

F10 is future packaging work. It includes an executable named
`dual-jbl-sound`, a Debian/Ubuntu `.deb` installer, an icon, a `.desktop`
launcher available to the local desktop panel, and installation, upgrade,
uninstallation, and offline tests without manually invoking Python. PyInstaller
or another packager must be evaluated when F10 begins. The resulting package
must document PipeWire, WirePlumber, and BlueZ system dependencies. Nothing in
F10 is implemented by this handoff.

## Validation performed for this change

- Git base refreshed from `origin/dev` at `4045556`.
- F00 integrated baseline: 13 tests and Ruff passed in the refreshed `.venv`.
- F01-001: `.venv/bin/python -m pytest -q` passed with 26 tests, and
  `.venv/bin/ruff check .` passed.
- `git diff --check` passed. No new dependency or system change is part of the
  task.
- The physical JBL devices were not available, so their compatibility remains
  pending.

## Owner next action

Review this closure branch and its evidence. If approved, Cristian performs the
push, pull request, review, and merge into `dev`. F01 must not start as part of
this handoff.
