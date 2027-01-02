# Changelog

## Unreleased — DJ-F03-012 diagnostic preparation

### Changed

- The unprivileged physical-diagnostics harness accepts an explicit 750 ms
  stream-local latency setting; the default remains 300 ms and 500 ms remains
  supported. This does not change product routing or global latency.

### Evidence

- The authorized 60-second mono AirPlay trial with the original combine route
  completed and cleaned up safely, but Cristian perceived intermittent cuts and
  the Sony output as subjectively more delayed. Aggregate counters showed no
  post-start queue waits or empty episodes; this does not establish a cause,
  synchronization, or an improvement at 750 ms.
- The subsequent 750 ms comparison completed with the queue full at shutdown,
  no post-start queue waits or empty episodes, and continued perceived cuts.
  The next controlled setting is 1000 ms with an explicit 128 KiB diagnostic
  buffer; neither setting establishes a root cause or synchronization.

## Unreleased — DJ-F03-003

### Added

- Added an owned PCM bridge contract and concrete PipeWire graph adapter for S16LE stereo stdout
  input, exact observed ports, bounded streaming, target-loss detection, and
  owned cleanup.

### Limits

- No live `pw-*` execution by Codex, route creation, audio storage, receiver
  startup, network listener, or LAN/iPhone validation is included.

## Unreleased — DJ-F03-002

### Added

- Added a pure, allowlisted Shairport Sync session configuration model and
  renderer for a future private stdout bridge.

### Limits

- No package installation, filesystem writer, receiver process, mDNS service,
  network listener, PCM bridge, AirPlay 1/2 claim, or fail-closed target
  guarantee is included.

## Unreleased — DJ-F03-001

### Added

- Added a read-only, injected capability probe for an already-installed
  `shairport-sync` executable using bounded `--version` and `--help` checks.

### Limits

- No package installation, receiver startup, mDNS advertisement, network
  listener, AirPlay 1/2 compatibility claim, or target fail-closed guarantee is
  included. These require later authorized work.

## Unreleased — DJ-F02-004

### Changed

- Documented the deferred physical-validation handoff after an authorized
  microphone baseline failed its signal-quality criterion; no offset or acoustic
  synchronization claim was made.

### Limits

- F02 software implementation is complete for L/R volume/profiles and requested
  fixed delay, but physical audibility, JBL reference validation, synchronization,
  and mono volume remain open.

## Unreleased — DJ-F03-003

### Added

- Owned foreground PCM bridge using native `pw-play --target` routing to the
  exact active sink, with bounded graph inspection, exact FL/FR link checks,
  target-loss handling, and process-owned cleanup.
- Recorded Dot's isolated virtual validation for L/R separation, mono stereo
  duplication, and safe cleanup after target removal.

### Limits

- This validates virtual PCM routing only. It does not validate AirPlay,
  iPhone/LAN operation, physical audibility, synchronization, or JBL devices.
- Do not stop the route concurrently with bridge inspection; stop the bridge
  first to avoid the session lock being occupied. No external-change
  atomicity is claimed.

## Unreleased — DJ-F03-004

### Added

- Gated foreground Shairport Sync supervisor mechanism with private ephemeral
  configuration, secret-free argv/diagnostics, separate stdout PCM and stderr,
  initial-PCM startup ordering, repeated gate/route health checks, cancellation,
  child supervision, unique per-run config directories, and owned bridge-first
  cleanup.

### Limits

- No effective launch gate is available until wildcard listener containment is
  independently verified. No receiver, mDNS, LAN, hardware, or service was
  started; iPhone/AirPlay validation remains pending.

## Unreleased — DJ-F03-005

### Added

- Pure nftables containment plan and read-only fail-closed gate for a future
  owner-operated hotspot test, including exact interface/peer/local checks,
  bounded TCP/UDP rules, IPv6 drops, and no-Avahi/no-flush boundaries.

### Limits

- No host firewall command, sudo/root helper, receiver, mDNS, LAN, or hardware
  was used. An isolated namespace-only nftables 1.1.3 check validated the
  synthetic rule boundary and fail-closed extra-address behavior; it was not
  AirPlay or physical validation. The owner must verify hotspot identity,
  addresses, free ports, and a reversible privileged operation before any real
  containment test. The plan covers only the declared classic TCP/UDP sockets;
  additional sockets require an explicit plan update.

## Unreleased — DJ-F03-006

### Added

- Bounded PCM batching and periodic ownership/route validation to reduce
  redundant graph scans during AirPlay bridge streaming while retaining
  fail-closed process, route, containment, and no-fallback checks.
- Added a 64 KiB consumer-owned PCM prebuffer with backpressure; the producer
  performs no graph or route checks, avoiding concurrent session-lock access.
- The isolated 300 ms stream-latency experiment remains harness-only; no CLI or
  global default was changed. The bridge now accepts a typed 100–1000 ms
  stream-local constructor option for controlled harness use.
- Recorded the first partial physical hotspot validation: receiver discovery,
  PCM delivery, audibility on both substitute outputs, and safe cleanup.

### Limits

- The physical stream was intermittent. This does not establish continuous
  playback, synchronization, latency, or general AirPlay compatibility. The
  virtual comparison improved throughput and reduced, but did not eliminate,
  digital gaps. No root cause is claimed and no physical smoothness is proven.

- A separate direct local-route control remained continuous for 15 seconds on
  both substitute A2DP outputs; it bypassed AirPlay and the supervisor and is
  therefore only a control, not an AirPlay acceptance result.
- A later authorized physical AirPlay retest with stream-local 300 ms latency
  reached nominal delivery with only occasional reported interruptions, but
  continuous playback and synchronization remain unproven.

## Unreleased — DJ-F03-007

### Added

- Optional in-memory PCM jitter aggregates with injectable monotonic clock,
  bounded queue occupancy, producer/consumer bytes, producer queue-full waits,
  startup/post-start consumer waits, and separate total-write versus observed
  capacity-wait durations. Immediate output readiness is not called
  backpressure.

### Limits

- No samples, endpoint identities, stderr, or per-block logs are retained. The
  isolated 60-second comparison was completed only in a private virtual
  PipeWire/WirePlumber session. Its aggregates locate observable waiting stages
  but do not distinguish intentional receiver idle from packet loss or
  attribute a cause to network, Bluetooth, or acoustics.
- The continuous 300 ms run transferred exactly 10,588,160 bytes in 60.024 s;
  controlled 300/500 ms pause runs preserved exact byte counts and showed
  estimated digital monitor gaps up to 460/420 ms respectively. These 10 ms-bin
  RAM-monitor estimates are not acoustic measurements, do not establish that
  500 ms is globally better, and do not close physical AirPlay acceptance.
- All isolated runs cleaned up their resources and preserved STOPPED/default
  state. Real AirPlay and physical validation remain separate work.

## Unreleased — DJ-F03-010

### Added

- Documented the unchanged-production comparison between the current
  `module-combine-sink` mono route and an experimental stereo null-sink plus two
  stereo-loopback route. Two isolated 60-second runs transferred exact bytes,
  observed zero 10 ms digital gaps in active windows, detected all 11 markers,
  and measured under 0.6% channel differences in the virtual graph.

### Limits

- The comparison remains virtual evidence only; it does not establish
  Bluetooth, acoustic, radio, or synchronization behavior, and it does not
  select a production winner. Capture startup/drain spans differ explicitly.

## Unreleased — DJ-F03-009

### Added

- Documented a single-output control protocol that reuses the existing owned
  PCM bridge and exact `pw-play` target without changing the dual-output product
  contract. The local WH-CH520 control was already observed for 60 seconds with
  10,584,000 bytes written, exit 0, and clean STOPPED/default state. The
  subsequent AirPlay comparison used a separate diagnostic pipeline and source.

### Limits

- This documentation does not add a production single-output mode or claim
  synchronization, acoustic equality, or general physical compatibility.

### Verified evidence

- Recorded the owner-authorized single-output AirPlay comparison to the exact
  Sony sink: 60.059 seconds, 10,731,520 input bytes, 10,649,600 output bytes,
  zero post-start queue waits/empty polls, no user-reported cuts, and clean
  receiver/guard/listener/route teardown with default preserved. The 81,920
  bytes remaining at planned stop were bounded queue/in-flight data. The
  single-output metrics are not directly comparable to the dual bridge
  harness; no cause, synchronization, or volume difference was proven.

- Added the private digital volume control result: at 100% in a two-null-sink
  graph, direct single-output and the real mono combine route both measured
  RMS 1,272.79 per output (0.000 dB difference). This is virtual software
  evidence only, not acoustic equality or a reason to raise gain. A matched
  combine-versus-two-loopback virtual comparison remains the next diagnostic.

## Unreleased — DJ-F03-008

### Added

- Added an unprivileged, dependency-injected physical-diagnostics harness with
  exact display-name/A2DP validation, required injected containment-gate and
  private-session checks, bounded timestamped numeric snapshots/deltas, random
  password display callback, distinct cancellation/failure/no-audio/early-EOF
  outcomes, and lock-protected owned-route cleanup/default preservation checks.
- Added a dry-run-only CLI entry point; live execution cannot bypass injected
  containment, route, supervisor, or default-sink dependencies.

### Verified evidence

- Recorded one owner-authorized real hotspot trial on `8d2e78f` with temporary,
  hash-verified extraction of official Debian Shairport Sync 4.3.7-1 and a
  manually operated temporary containment guard. Two A2DP substitutes ran in
  mono at 300 ms; the successful 60-second attempt transferred 10,960,896 input
  bytes and 10,895,360 output bytes at approximately 176,400 B/s. Both outputs
  were reported audible, but brief cuts remained. Cleanup preserved
  STOPPED/default state. Post-start samples had 65,536-byte current/high-water,
  zero queue waits/empty episodes, 61.586 s producer full-queue waiting over
  784 calls, 7.722 s output-capacity waiting over 374 calls, and 0.152 s maximum
  total write time. These observations rule out only observed prefetch
  starvation in that run, not an audible-gap cause.

### Limits

- No receiver, audio, network, firewall, microphone, Bluetooth, or hardware
  test is automated by the repository. The real trial was owner-operated and
  required the external containment wrapper; it did not establish
  synchronization, acoustic latency, or root cause. Brief cuts remained, so
  physical acceptance and diagnosis remain open. No private addresses,
  credentials, raw logs, or recordings are retained.

## Unreleased — DJ-F02-003

### Added

- Added typed 0–1000 ms per-role fixed delay requests to L/R route creation,
  private session restoration, and `delay get` reporting.

### Limits

- Delay requests are software creation parameters, not acoustic measurements,
  live controls, automatic calibration, or synchronization proof.
- Recorded Dot's virtual 0/0, +200, and -200 ms digital pulse results and the
  authorized A2DP transport check, without upgrading them to acoustic proof.

## Unreleased — DJ-F02-002

### Added

- Added explicit `volume get/set` commands for active L/R playback streams.
- Added named A/B volume profiles with strict private storage, atomic writes,
  explicit apply, and verified best-effort rollback.

### Limits

- Profiles are not auto-applied; mono volume, latency, physical audibility, and
  synchronization remain outside this work unit.
- Recorded isolated CLI/profile validation, including safe missing-name
  handling, protected legacy configuration, explicit apply, and the distinction
  between named profiles and native PipeWire stream restoration.

## Unreleased — DJ-F02-001

### Added

- Typed 0–100 route-volume operations for owned active L/R playback streams,
  with fresh ownership checks and readback.
- Recorded Dot's isolated virtual-only validation: independent A/B stream
  volume changes, unchanged master/mute/default state, and clean teardown.

### Limits

- CLI, persistent profiles, mono volume, physical volume, and latency remain
  outside this work unit.
- The validation did not establish physical audibility, hardware compatibility,
  latency, or synchronization.

## Unreleased — DJ-F01-006

### Changed

- Recorded F01-001 through F01-005 as integrated and reconciled the current
  CLI, architecture, roadmap, and handoff status.
- Added the proposed, not-started F02 sequence for volume and latency work.

## Unreleased — DJ-F01-005

### Added

- CLI L/R lifecycle with an owned null-sink and fixed-target loopback
  graph, including cross-process session recovery and safe rollback.
- Exact canonical ownership checks for all L/R modules and destinations.
- Authorized CLI validation with two A2DP substitute devices, including LR
  start/status/stop and a 12-second stereo synthetic stream.

### Limits

- The validation does not establish physical audibility or synchronization;
  latency and JBL compatibility remain unverified.

## Unreleased — DJ-F01-004 (historical entry)

### Added

- Real CLI lifecycle for one temporary mono route across separate processes.
- Private XDG runtime session state with ownership validation, atomic writes,
  non-blocking locking, safe recovery, status, and idempotent stop.
- Authorized live CLI validation recorded for independent-process start,
  status, duplicate-start rejection, one-source/two-sink software routing, and
  clean stop.

### Limits

- L/R, volume, latency, reboot persistence, audibility, synchronization, and
  JBL compatibility remain unimplemented or unproven.

## Unreleased — DJ-F00-004

### Added

- `docs/PROJECT_STATUS.md` with the verified F00 state and DJ-F00-003 evidence.
- `docs/HANDOFF.md` with review boundaries, the reconciled F00–F10 plan, and
  the future F10 packaging scope.
- `docs/DECISIONS.md` with durable architecture, compatibility, CI, and phase
  sequencing decisions.

### Changed

- Expanded `docs/ROADMAP.md` to match the owner-approved F00–F10 master plan.
- CI now installs the pinned development tools from `requirements-dev.txt`.

### Validation note

The substitute-device result is software transport evidence only. JBL physical
validation, acoustic synchronization, latency measurement, and application
routing remain pending and require explicit authorization where system or
hardware changes are involved.

## Unreleased — DJ-F03-011 findings

- Recorded the experimental stereo-loopback mono candidate as NO-GO for product
  promotion after physical comparison; the original combine-sink mono route
  remains the supported implementation.

### Latest physical result

- The authorized 1000 ms / 128 KiB run completed and cleaned up safely, but
  intermittent cuts remained, perceived roughly every 7 and 3 seconds after
  the first 7 seconds. Input/output were 10,780,672 / 10,649,600 bytes; the
  131,072-byte residual queue matched the configured high-water bound. There
  were no startup or post-start queue waits or empty episodes. Producer
  maximum wait was 0.1120 s; write maximum was 0.1612 s across 319 waits and
  10.0317 s accumulated. This does not establish a cause, radio attribution,
  synchronization, or improvement from 1000 ms.

## Unreleased — AirPlay backend investigation

- Read-only source review of Shairport Sync 4.3.7 confirms that the stdout
  backend provides PCM without timing feedback, while the PulseAudio backend
  targets a named `pa.sink` but does not set `PA_STREAM_DONT_MOVE`; the Debian
  build exposes no native PipeWire backend.
- A private PipeWire/PipeWire-Pulse probe with two null sinks and a `pacat`
  client carrying `node.dont-fallback`, `node.dont-reconnect`, and
  `node.dont-move` preserved all three properties and the explicit
  `target.object` in the observed PipeWire node. Removing the owned sink did
  not show a move to another sink in the immediate snapshot. This is not a
  Shairport run, timing result, or physical validation.
- PulseAudio remains an isolated experiment candidate only; no production
  backend switch is justified yet.

### PulseAudio target-loss virtual probe

- Repeated the probe with a private PipeWire 1.4.2, WirePlumber 0.5.8
  `policy` session and private PipeWire-Pulse socket. Two null sinks were
  created and a `pacat` stream was explicitly targeted to the owned sink.
- The real PipeWire graph showed two active links from the Pulse stream to the
  owned sink. The stream retained `target.object` plus
  `node.dont-fallback=true`, `node.dont-reconnect=true`, and
  `node.dont-move=true`. After unloading the owned sink, the stream and its
  links disappeared within the bounded observation; no link to the alternate
  sink was observed.
- This validates property propagation and immediate target-loss behavior for
  an equivalent Pulse client, not Shairport's own backend or long-term timing.
  The isolated policy selected its own `auto_null` default, so default-sink
  preservation was not accepted as a product conclusion.

## Unreleased — DJ-F04-001 Bluetooth source evidence

- An owner-authorized read-only observation found a phone Bluetooth card in
  `audio-gateway`, an active `Stream/Output/Audio` node with
  `api.bluez5.profile=a2dp-source` and SBC, and two active links to the local
  ALSA sink. Two remote headphone sinks remained `a2dp-sink` and suspended.
- The owner moved only the observed phone sink-input to the Sony sink for a
  bounded trial. The stream became RUNNING, then disappeared on its own; the
  user heard interrupted music and the stream ended without changing the
  default or leaving a route. This is transport evidence only, not a cause,
  RF diagnosis, or three-device acceptance.
- The next controlled comparison is phone-to-host-to-one-headphone with the
  other headphone powered off, only after explicit authorization.

## Unreleased — DJ-F04-001 dual-input harness

- Prepared, but did not run, an owner-invoked temporary harness for the next
  dual Bluetooth input control. It uses the existing mono combine route and
  exact runtime source/output observations; it moves only the observed phone
  sink-input and performs bounded owned cleanup.
- The harness rejects unrelated playback, ambiguous or non-A2DP source nodes,
  target/link changes, and non-running selected outputs. It never changes
  pairing, profiles, volume, mute, default, services, or system configuration.
- Physical dual-input acceptance remains pending; the harness is outside the
  repository and does not store PCM, raw logs, or private identifiers.

## Unreleased — DJ-F04-001 dual-input observation

- Owner-authorized original-combine control ran for 60.3 seconds with one phone
  A2DP source and two A2DP headphone sinks. Exact source identity, two owned
  links, both RUNNING outputs, cleanup, source restoration, and default
  preservation were verified. Both outputs were audible, but intermittent cuts
  remained; continuity, synchronization, and root cause are unproven.
- PipeWire 1.4.2 source/plugin inspection found transport-derived decoder
  buffering, `clock.quantum-limit`, and silence padding for short decoded
  buffers. No installed `bluez5.decode-buffer.latency` property was found.
  No global tuning or BlueZ upgrade was made.
- iOS/Android app routing was assessed as non-portable for arbitrary two-A2DP
  output: iOS documents A2DP output and constrained multi-route modes, while
  Android's combined routing is a privileged-app capability.

## Unreleased — DJ-F04-002 stability diagnostics

- Defined three mutually exclusive input modes: local Debian audio, Bluetooth
  phone ingress, and experimental AirPlay. Automatic switching and UI/API
  selection remain out of scope; the existing dual engine is not duplicated.
- Added `tools/bluetooth_stability_diagnostics.py`, a read-only aggregate
  collector with hermetic tests. It compares source identity/topology,
  connectivity, RUNNING sinks, exposed error deltas, and default changes over
  a bounded owner-run interval without storing PCM, raw logs, or private IDs.
- The diagnostic protocol covers local dual, phone-to-internal, phone-to-Sony,
  and phone-to-dual cases. It explicitly treats decoder silence padding as a
  limitation and does not infer RF cause, synchronization, or continuity from
  zero counters.

## Unreleased — DJ-F04-002 diagnostic audit hardening

- Closed the diagnostic case vocabulary and required explicit destinations.
- Topology now requires active links to the selected PipeWire destination node
  IDs; two links to one sink do not count as dual coverage. Generic
  connected/RUNNING counts are retained only as context, and dual combine
  cases remain endpoint-coverage observations when the intermediate owned node
  is not proven by the collector.
- Replaced synthetic error zeros with read-only `pw-top` ERR sampling correlated
  to current `pw-dump` node IDs and serials. Missing, reset, or changed
  coverage is reported as unknown.

## Unreleased — DJ-F04-003 Bluetooth stability findings

- Recorded owner-authorized 90-second controls for phone-to-internal, phone-to-
  dual, and local-to-dual paths using the original combine route. Ownership,
  cleanup, default preservation, and aggregate ERR coverage were verified.
- Phone-internal was reported uninterrupted; phone-dual had interference and
  near-cuts; local-dual was substantially better by owner report. These are
  observations, not acoustic measurements or causal proof.
- Proposed F04-004 as a read-only/private-session investigation of transport,
  graph, counters, and version-supported decoder buffering. No blind buffer or
  system/BlueZ/Wi-Fi/codec change is authorized.

## Unreleased — DJ-F04-004 BlueZ transport diagnostics

- Added a separate hermetic/read-only `MediaTransport1` ObjectManager
  diagnostic for A2DP role/state transitions, identity replacement, and
  optional BlueZ delay coverage.
- Verified the BlueZ 5.84 property shape read-only without acquiring or changing
  transports. Delay is retained in the documented one-tenth-millisecond unit,
  not presented as acoustic latency; configuration bytes and private object
  paths are excluded.
- No physical control was repeated. Missing decoder-underrun telemetry remains
  an explicit limitation rather than a synthetic zero.

- Hardened F04-004 selection to exact Device1 Alias/Name role selectors,
  normalized dbus-python numeric wrappers, bounded ObjectManager calls, and
  per-role delay coverage that remains incomplete when an expected role is
  missing.

## Unreleased — DJ-F04-005 Bluetooth transport findings

- Documented the existing local-dual/phone-idle control and phone-active
  comparison, including aggregate ERR/state/delay/identity coverage and the
  observed phone transport disappearance.
- Proposed F04-006 as an explicit loss/waiting/manual-recovery design. No
  Bluetooth settings, routes, codecs, BlueZ version, or system configuration
  were changed.

## Unreleased — DJ-F04-006 Bluetooth input session

- Added a pure, tested Bluetooth input lifecycle contract with explicit
  generation/nonce selection, exact transport/stream ownership correlation,
  fail-closed loss handling, and bounded manual recovery semantics.
- Both A2DP UUID contexts are accepted as context; source direction requires
  the explicit PipeWire A2DP source stream observation.
- No Bluetooth, PipeWire, route, system, network, or hardware state was
  changed; adapter/session integration remains a separate next unit.

- Tightened F04-006 with exact Device1-path binding, mandatory confirmed route
  ownership, generation-aware stop, nonce freshness, and redacted repr fields.

## Unreleased — DJ-F04-007 Bluetooth input adapter

- Added a read-only, injected BlueZ/PipeWire adapter and coordinator with
  exact Device1, transport, source-node, target, ownership, and stereo-link
  validation.
- Missing or ambiguous observations fail closed and route cleanup remains
  delegated to the current F04-006 owned session; no host integration was run.

- Added pure raw snapshot parsing for the exact BlueZ Device/transport and
  PipeWire Device/node/port/link join; malformed or ambiguous graph data fails
  closed without host mutation.

- Corrected raw graph parsing to the observed `device.id`, `info.direction`,
  and Link `info.state`/endpoint fields, with normalized dbus Boolean coverage.

- Normalized observed PipeWire Port `info.direction` values and rejected
  conflicts with the fallback property; recorded the limited private schema
  probe without claiming link integration.

## Unreleased — DJ-F04-008 private integration boundary

- Added a synthetic raw-graph integration test for exact links, source loss,
  owned cleanup, and explicit fresh recovery.
- Recorded Dot's bounded private PipeWire/WirePlumber observation: negotiated
  FL/FR ports, two active links to the owned null sink, alternate-sink survival
  after owned-target destruction, and cleanup across 22 observations. The
  repository's parser/session tests remain hermetic; BlueZ identity was a
  fixture and no physical/Bluetooth validation is implied.

## Unreleased — DJ-F04-009 SBC congestion findings

- Recorded owner-authorized local-control and dual-route SBC observations and
  the bounded temporary log evidence of reduce/increase bitpool events.
- Documented that PipeWire 1.4.2 drops a packet on transport `-EAGAIN`, while
  no per-device bitpool knob was verified.
- Kept production routing unchanged; `combine.latency-compensate` is documented
  as a future controlled delay experiment, not as a packet-loss fix.
