# Architecture

## Layers

```text
Web UI / CLI
      |
Local transport API
      |
Application services
      |
Domain models and policies
      |
Audio and system adapters
  |       |        |        |
PipeWire  BlueZ  AirPlay  Config
```

### Domain

Owns device identities, route modes, volume policies, latency profiles, and
validation rules. It must not import subprocess, PipeWire, BlueZ, HTTP, or UI
packages.

### Application

Coordinates use cases such as discover outputs, start a route, stop a route,
read status, and change one output's volume. It depends on adapter interfaces,
not concrete commands.

### Infrastructure

Contains adapters for `wpctl`, `pactl`, `pw-link`, PipeWire APIs, BlueZ, and
Shairport Sync. Every external command needs bounded execution, typed parsing,
and explicit error mapping.

### Transport and UI

The CLI and future web application are thin clients of application services.
The web API should bind to localhost by default and require an explicit
authentication design before any wider network exposure.

## Initial routing direction

PipeWire `combine-stream` is the preferred first routing strategy because it
can expose a virtual sink and forward audio to matched outputs. Its latency
compensation must be validated against real Bluetooth devices. Independent
streams or explicit links remain alternatives when per-output control or
recovery requires them.

## Dependencies

### Runtime system dependencies

- Python 3.11 or newer.
- PipeWire and WirePlumber.
- BlueZ and a working Bluetooth adapter.
- `pactl`, `wpctl`, and optionally `pw-link` for diagnostics and control.
- Shairport Sync is a planned integration, not a current project dependency.

### Development dependencies

Pytest and Ruff are pinned in `requirements-dev.txt`. They must be installed
only inside `.venv`.

## Boundaries and risks

- Bluetooth codec and device firmware can introduce variable latency.
- Sink names and availability can change across reconnects.
- PipeWire is normally a user-session service, not a system daemon boundary.
- AirPlay reception and Bluetooth output add independent buffering domains.
- Physical measurement is required before claiming synchronization.
- A future web API is a security boundary even when it binds to localhost.

## Foundation status

This document describes the target architecture. The current MVP still only
lists sinks and persists target queries; it does not implement this routing
engine.
