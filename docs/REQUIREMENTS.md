# Requirements

## Product scope

Dual JBL Sound is a local-first Linux application for routing one audio source
to two independent Bluetooth A2DP output devices. The core must remain
manufacturer-agnostic; JBL Charge 3 and JBL Go 3 are test devices only.

The application must work without Internet access after installation. Internet
may be required during development to obtain packages, but not for local audio
routing or control.

## Functional requirements

### FR-01 — Output discovery

The system shall discover available PipeWire audio outputs and identify their
stable runtime properties without assuming a device brand.

### FR-02 — Target selection

The user shall select two distinct output devices. Missing, ambiguous, or
duplicated targets shall fail with actionable errors.

### FR-03 — Simultaneous playback

The system shall route the same source stream to both selected outputs.
Successful routing must be verified through runtime state, not configuration
alone.

### FR-04 — Independent volume

The user shall set and read the volume of each output independently.

### FR-05 — Independent latency

The system shall represent a per-output latency offset and apply a validated
compensation strategy. Automatic synchronization is not considered complete
until measured with physical devices.

### FR-06 — AirPlay reception

The system shall provide a local AirPlay receiver integration, expected to use
Shairport Sync or an equivalent adapter, and expose its stream to the routing
engine.

### FR-07 — Lifecycle

The user shall start, inspect, and stop a route. Device disappearance and
PipeWire session loss shall produce a recoverable, observable state.

### FR-08 — Local control API

The application shall expose a local API for the future web interface. The API
must not expose raw shell execution or unrestricted system control.

## Non-functional requirements

- Support Debian and Ubuntu releases with PipeWire, WirePlumber, and BlueZ.
- Run with a normal logged-in user session; root privileges are not required.
- Keep OS and audio-server commands behind typed adapters.
- Keep domain logic independent of PipeWire, BlueZ, GTK, and HTTP libraries.
- Provide deterministic unit tests and explicit integration-test boundaries.
- Provide structured diagnostics without leaking secrets or credentials.
- Keep code files at or below 400 lines.
- Document compatibility as verified, inferred, or pending physical validation.

## Explicit exclusions for the foundation phase

- No PipeWire routing engine implementation.
- No AirPlay receiver implementation.
- No web UI implementation.
- No claim that the reference JBL devices are compatible until tested.
