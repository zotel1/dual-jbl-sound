# Roadmap

## Phase 0 — Foundation

**Status:** current task.

- Establish repository rules and documentation.
- Define requirements, architecture, security, testing, and Git workflow.
- Keep the existing MVP behavior unchanged.

**Acceptance:** documentation is committed on the feature branch; tests and
Ruff run or their environment blocker is recorded.

## Phase 1 — Audio domain and application boundary

- Define device, route, volume, latency, and lifecycle models.
- Introduce adapter protocols and an application service.
- Move validation out of CLI-specific code.

**Acceptance:** unit tests cover valid routes, ambiguous devices, missing
devices, duplicate targets, and lifecycle error states.

## Phase 2 — PipeWire integration

- Discover real sinks through an adapter.
- Implement a first `combine-stream` route.
- Add status, stop, timeout, and recovery handling.

**Acceptance:** an integration session creates and removes a route using two
real A2DP sinks; no physical compatibility claim is made before the test.

## Phase 3 — Volume and latency control

- Implement per-output volume.
- Add latency offsets and calibration data models.
- Measure output timing with the reference devices.

**Acceptance:** independent volume changes are observable per sink and latency
measurements are recorded with repeatable test conditions.

## Phase 4 — AirPlay receiver

- Integrate Shairport Sync behind an adapter.
- Run it as a user-session service.
- Feed its stream into the routing engine.

**Acceptance:** an iPhone discovers the receiver and audio reaches both outputs
on a local network without Internet access.

## Phase 5 — Local API and web UI

- Expose typed local application use cases.
- Add status, output selection, volume, latency, and lifecycle views.
- Add authentication before any non-local binding is supported.

**Acceptance:** Safari can control the local application without shell access,
and API tests cover authorization and invalid input.
