# Roadmap

## F00 — Audit and foundation

**Status:** integrated and closed.

- Audit the host and repository without making compatibility claims beyond the
  evidence.
- Establish requirements, architecture, security, testing, and Git workflow.
- Record verified Bluetooth transport evidence and its limitations.

**Acceptance:** the repository state, evidence, observed-versus-inferred
claims, and pending validation are documented; tests and Ruff run or their
environment blocker is recorded.

## F01 — Dual audio engine

**Status:** integrated; closure pending owner approval.

- Define device, route, volume, latency, and lifecycle models.
- Introduce domain and application boundaries with adapter protocols.
- Implement the PipeWire adapter and first dual-output routing behavior.

**Acceptance:** unit tests cover valid routes, ambiguous or missing devices,
duplicate targets, lifecycle failures, and adapter error mapping; an explicitly
prepared integration session verifies mono/LR route creation and teardown.

The current acceptance is software-only. Physical audibility, synchronization,
latency compensation, and JBL compatibility remain separate validation flags.

## F02 — Latency and volume

**Status:** F02-001 through F02-003 integrated. F02-004 has a documented
physical-validation handoff; controlled acoustic retest and acceptance remain
open. Later work requires owner authorization.

Sequence: F02-001 volume contracts and bounded per-output operations (integrated);
F02-002 secure persistence and CLI volume controls where ownership is proven
(integrated); F02-003 fixed creation delay requests and evidence-based timing
measurement (integrated); and F02-004 authorized physical measurement and
closure, currently deferred pending a controlled environment. Do not promise
synchronization before F02-004 evidence.

- Implement per-output volume control.
- Represent latency offsets and calibration data.
- Measure output timing with authorized physical devices.

**Acceptance:** independent volume changes and repeatable latency measurements
are observable per output. Synchronization is not claimed without physical
evidence.

## F03 — AirPlay

**Status:** F03-001 integrated; F03-002 plan integrated; F03-003 owned PCM
bridge contract implemented locally. No receiver or system bridge is started.
F03-004 requires separate authorization.

- Integrate Shairport Sync or an equivalent receiver behind an adapter.
- Run it as a user-session service and feed its stream to the routing engine.

Sequence: F03-001 read-only capability probe (integrated); F03-002 authorized
package/runtime plan and safe config serialization; F03-003 owned PCM bridge contract and fallback-safety validation; and
F03-004 local iPhone/LAN validation and closure. Before F03-003 can start,
verify network containment; `general.interface` alone is not a socket/firewall
boundary. AirPlay 1 is the initial
candidate because Debian provides a stable package, but the probe does not
claim AirPlay 1/2 compatibility.

**Acceptance:** an iPhone discovers the receiver and audio reaches both outputs
on a local network without Internet access.

## F04 — Bluetooth audio input

Evaluate Bluetooth input as a separate capability. Document supported profiles,
constraints, and security boundaries before implementation.

## F05 — Local REST/WebSocket API

- Expose typed local application use cases.
- Add status, output selection, volume, latency, and lifecycle endpoints.
- Add authentication before any non-local binding is supported.

## F06 — Web/PWA

Provide a browser interface over the local API for status, output selection,
volume, latency, and lifecycle controls.

## F07 — Offline, QR, and local network

Support authorized local-network onboarding and offline operation, including
QR-based setup where its security and lifecycle are specified.

## F08 — Automatic calibration

Add an evidence-based calibration flow only after latency models, measurement
conditions, and device-specific limitations are defined.

## F09 — Secure online deployment evaluation

Evaluate online deployment only if Cristian explicitly authorizes it. It is
not a requirement to expose the control surface publicly or to add Internet
dependencies to local operation.

## F10 — Linux packaging and distribution

- Package an executable named `dual-jbl-sound`.
- Provide a Debian/Ubuntu `.deb` installer.
- Include an icon and `.desktop` launcher available to the local desktop panel.
- Test installation, upgrade, uninstallation, and offline use without manually
  invoking Python.
- Evaluate PyInstaller or another suitable packager when this phase begins.
- Document PipeWire, WirePlumber, and BlueZ system dependencies.

F10 is not implemented during the current F02 handoff.

## F04 — Bluetooth audio input

**Status:** F04-001 feasibility and staged validation plan prepared; no Bluetooth
input implementation or device validation has started.

The first candidate is classic Bluetooth A2DP input from a phone to the Debian
host. In this direction the host must act as the local A2DP sink; the phone's remote A2DP source is expected to produce a dynamic PipeWire
Bluetooth media node/stream, not a phone sink monitor. PipeWire 1.4.2's BlueZ
implementation creates an A2DP source stream that is normally
`Stream/Output/Audio`; it can become `Audio/Source` only when the explicit
`bluez5.media-source-role=input` behavior is selected. WirePlumber may
automatically link that stream to the default sink. This is distinct from a
headset microphone or an HFP/HSP capture profile.

Sequence: read-only profile/capability inspection; owner-operated phone pairing
without playback; one-output ingress test; mono dual-output test; L/R test;
loss/cleanup/default-preservation validation; then a decision on implementation.
The product must not change pairable/discoverable state, trust, profiles,
defaults, volume, or services automatically.

Acceptance requires exact runtime ownership of the dynamic Bluetooth source
stream and the created ingress stream/module, no fallback or default routing after target
loss, clean stop, and explicit physical evidence. Three-Bluetooth-link
operation (phone to host plus host to two A2DP outputs) must be treated as a
separate stress condition and must not be presented as synchronized by design.

F04-001 source note: PipeWire 1.4.2 BlueZ source code creates the dynamic A2DP
source node/stream from a remote A2DP source; it is not a phone `Audio/Sink`
monitor. See `bluez5-device.c` lines 1015-1034 and `media-source.c` lines
928-935 and 1766-1767 at
https://raw.githubusercontent.com/PipeWire/pipewire/1.4.2/spa/plugins/bluez5/bluez5-device.c
and
https://raw.githubusercontent.com/PipeWire/pipewire/1.4.2/spa/plugins/bluez5/media-source.c.
The graph must be inspected read-only after pairing and, if necessary, after a
consented low-volume playback start; abort if policy has linked it to the
wrong/default sink.
