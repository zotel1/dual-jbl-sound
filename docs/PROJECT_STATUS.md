# Project Status

## Current phase

**F00 — Audit and foundation: closure pending owner review.** F00-001 is
closed, F00-002 is integrated in `dev`, and F00-003 is complete. F00-004
consolidates the verified state; it does not start F01.

## Verified repository state

- DJ-F00-002 is present in `dev` at `23e987d` and in `main` at `8c5cfe8`.
- The MVP lists sinks through `pactl`, validates target selection, and
  persists local configuration.
- The application does not yet implement a dual-output audio engine, volume or
  latency control, AirPlay, a REST/WebSocket API, or a web/PWA interface.
- CI runs Ruff and pytest on Python 3.11. Its development tools are installed
  from the pinned `requirements-dev.txt` file; the latest known F00-002 CI was
  green.

## DJ-F00-003 evidence

The host evidence was collected on Debian 13.8 with kernel
`6.12.122+deb13-amd64`, PipeWire 1.4.2, WirePlumber 0.5.8, and BlueZ 5.84-1
after the authorized package update.

JBL Charge 3 and JBL Go 3 were not physically available. Cristian authorized
Logitech G435 and Sony WH-CH520 as temporary substitutes; the JBL devices
remain future validation targets.

With the original BlueZ 5.82-1.1, each substitute worked individually in A2DP,
but the pair did not remain connected in A2DP. The observed failures included
`org.bluez.Error.Failed` with `br-connection-create-socket` and
`br-connection-aborted-by-local` during reconnection. Depending on connection
order, the Sony device fell back to HFP mono at 16 kHz or disconnected.

A temporary isolated daemon test with BlueZ 5.84-1 demonstrated both
substitutes connected as A2DP sinks. Two low-amplitude synthetic five-second
signals sent to separate sinks were simultaneously `RUNNING`, not corked, and
both playback processes exited successfully. After the authorized local
installation, the same transport-level result was reproduced.

The result is consistent with the upstream BlueZ fix that permits reuse of a
local SEP by multiple streams: [BlueZ commit 05f8bd4](https://github.com/bluez/bluez/commit/05f8bd4),
[issue 1037](https://github.com/bluez/bluez/issues/1037), and
[issue 1064](https://github.com/bluez/bluez/issues/1064).

## Observed versus inferred

### Observed

- Two substitute devices can connect simultaneously as A2DP sinks on this
  host with BlueZ 5.84-1.
- PipeWire exposes two sinks at 48 kHz, two channels, `s16le`.
- Two independent synthetic streams can remain `RUNNING` concurrently for the
  test interval.
- The package update changed only BlueZ: one package upgraded, no new or
  removed packages, and PipeWire/WirePlumber were not changed.

### Inferred or not established

- The upstream fix is relevant to the observed failure, but compatibility is
  not universal across devices, distributions, codecs, or firmware.
- The test proves software transport and concurrent sink activity only. It does
  not prove physical audibility, acoustic synchronization, latency
  compensation, dual routing by the application, or production readiness.
- The sink indices reported during testing are ephemeral and must not become
  application constants.

## Constraints and pending validation

- Do not repeat physical or system-level tests without explicit authorization.
- Do not generalize the BlueZ 5.84 result to other machines or recommend
  replacing the system daemon automatically.
- BlueZ 5.84-1 was obtained from the Debian historical archive and is not the
  normal Trixie stable package path. Evaluate a safe official update when one
  is available.
- Future evidence must avoid MAC addresses, pairing keys, credentials, private
  backup paths, and complete logs.
