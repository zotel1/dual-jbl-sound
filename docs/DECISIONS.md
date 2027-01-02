# Decisions

## D-001 — Keep the core manufacturer-agnostic

JBL Charge 3 and JBL Go 3 remain reference validation devices, not domain
assumptions. Device discovery and routing must use runtime capabilities and
stable properties rather than brand-specific names.

## D-002 — Record DJ-F00-003 as transport evidence, not compatibility proof

The Logitech G435 and Sony WH-CH520 were authorized substitutes because the JBL
devices were unavailable. BlueZ 5.84-1 enabled simultaneous A2DP transport for
those substitutes on the tested host, but the result does not establish JBL
compatibility, physical audibility, synchronization, latency compensation, or
application-level dual routing.

## D-003 — Do not hard-code runtime sink indices

PipeWire sink indices are ephemeral. Future routing code must resolve outputs
through validated runtime identity and capability data, then handle reconnects
and disappearance explicitly.

## D-004 — Keep the BlueZ update host-local and temporary in scope

BlueZ 5.84-1 was installed only on the validated host after simulation and
rollback checks, with no testing repositories or unrelated audio packages. It
is a historical Debian package rather than a general deployment recommendation.
Future machines require their own compatibility and package-source review.

## D-005 — Pin CI tools through the development requirements file

CI installs `requirements-dev.txt` instead of separately requesting unpinned
pytest and Ruff versions. This keeps local and CI quality gates on the same
versions without changing functional code or dependency versions.

## D-006 — Defer implementation phases

F00 closure does not implement the dual audio engine or any later phase. F01
must first establish domain/application contracts, a PipeWire adapter, and
routing behavior with tests before latency, AirPlay, API, UI, offline, or
packaging work proceeds.

## D-007 — Keep output identity opaque to the domain

The domain carries a runtime-resolved opaque identity and never persists or
interprets numeric PipeWire or pactl sink indices. Display names and metadata
are descriptive; adapters own how identities are discovered and resolved.

## D-008 — Validate a two-output plan before adapter mutation

The application service resolves exact or unique substring queries and validates
exactly two distinct outputs before calling `start_route`. The adapter owns
route handles and lifecycle state; configuration persistence is not evidence of
an active route.

## D-009 — Defer audio signal semantics

`mono` means the same source is assigned to both outputs and `lr` means left/right
distribution. Downmixing and sample mixing are not part of F01-001; volume and
latency policies belong to F02.

## D-010 — Use pactl JSON for read-only discovery

The first infrastructure adapter uses only `pactl -f json list sinks` through a
user-session command runner with a positive bounded timeout and no shell. Sink
`name` is the adapter-resolved opaque identity; numeric `index` values are
ignored.

## D-011 — Keep discovery metadata allowlisted and profile-neutral

Discovery exposes only state, sample specification, driver, `device.api`, and
selected BlueZ profile/codec values. It includes A2DP, HFP, local, and other
outputs without filtering by manufacturer or assuming Bluetooth implies A2DP.
Missing descriptions use a local label, and command/JSON/shape/identity errors
fail explicitly as `AudioAdapterError`; routing lifecycle methods remain
unimplemented until a later work unit.

## D-012 — Use module-combine-sink for the first mono route

The temporary mono route uses PipeWire's PulseAudio compatibility module
`module-combine-sink` with `sinks`, `channels=2`, and an explicit
`channel_map=front-left,front-right`; it does not use `slaves`, downmix, or
latency compensation. This matches the [PipeWire Combine Sink options](https://docs.pipewire.org/page_pulse_module_combine_sink.html).

## D-013 — Route lifecycle is instance-owned and ephemeral

A route handle is valid only in the adapter instance that created it. The
adapter retains the generated virtual sink name, module ID, and exact
destination arguments in memory, verifies ownership before unload, and never
persists numeric IDs or changes the user's default sink.

## D-014 — Keep LR and physical claims deferred

F01-003 supports only duplicated stereo `mono`; `lr` remains explicitly
unsupported. Active status means the owned module, virtual sink, and destination
identities are observed, not that audio is audible or synchronized. Latency,
volume, and physical validation remain future work.

## D-015 — Bound route reconciliation and refuse ambiguous cleanup

Temporary route materialization and cleanup use finite polling limits. Cleanup
may unload only a module whose generated sink name and exact route arguments
match the in-memory route; if a generated sink or conflicting module remains
without proof of ownership, the adapter reports the safe generated sink name
instead of unloading an ambiguous module. The user's default is checked again
after materialization before a handle is returned.

## D-017 — Keep one route session in private XDG runtime state

CLI lifecycle state is temporary and user-local under
`$XDG_RUNTIME_DIR/dual-jbl-sound/`. It uses a 0700 directory, 0600 atomic JSON
record, and a non-blocking `fcntl.flock` on a stable lock inode held across the
full lifecycle operation. The record contains only ownership data required to revalidate the
generated sink and exact destinations between processes. The legacy HOME
`ConfigStore` is not route activity evidence, there is no public `/tmp` fallback,
and the same-UID process boundary is explicitly limited rather than treated as
strong security isolation.

## D-016 — Record software routing evidence without overclaiming acoustics

The authorized live validation demonstrated one synthetic source routed through
the temporary mono virtual sink to Logitech G435 and Sony WH-CH520 A2DP sinks,
with clean stop and unchanged default sink. This is evidence of software
routing and lifecycle behavior on the tested host only. It is not evidence of
audibility, acoustic synchronization, latency compensation, or JBL compatibility.

## D-018 — Implement L/R as an owned, fixed-target module graph

The L/R route uses one generated stereo null sink and two mono loopbacks pinned
to the selected destinations. Each loopback uses explicit source/sink targets,
no-move flags, playback remixing, and single-valued stream properties selecting
FL or FR capture and MONO playback. This fixes both loopback ends without
remap-source capture fallback. The adapter derives the exact three-module plan
during recovery and refuses altered or ambiguous resources. This is a configuration/lifecycle decision, not proof of channel
isolation; an authorized virtual-sink FL/FR measurement is required before
physical validation.

## D-019 — Probe AirPlay capabilities before installing or starting a receiver

F03-001 adds only a read-only `AirPlayCapabilityProbe`. It checks an already
available `shairport-sync` executable with fixed `--version` and `--help`
arguments, bounded timeout, no shell, and an injected runner for tests. Missing
executables and command failures return an unavailable result without exposing
stderr or starting a receiver. Backend hints are conservative standalone-token
matches; the probe does not infer AirPlay 1/2 support, advertise mDNS, open
ports, or claim PulseAudio target fail-closed behavior.

The Debian Trixie candidate is Shairport Sync 4.3.7-1 and depends on Avahi and
PulseAudio libraries. Its documented PulseAudio backend accepts `pa.sink`, but
the inspected backend does not prove a no-fallback stream guarantee. F03-002
must therefore design explicit ownership and fallback validation before any
installation or receiver lifecycle work is authorized.

## D-020 — Use a private stdout plan before direct PulseAudio binding

The F03-002 plan renders only a user-session Shairport Sync configuration with
an explicit interface, non-privileged RTSP/UDP ports, mandatory private
password, Avahi discovery, stereo playback, and the `stdout` audio backend.
The future supervisor will pass only `-c <private-config> -o stdout`; secrets
are never placed in argv or logs. This is a plan/serializer, not a receiver
runtime or filesystem writer. The configured interface is not a socket or
firewall boundary: Shairport Sync 4.3.7 binds a wildcard listener, while
`general.interface` limits mDNS advertisement only. Containment must be
verified and agreed before any LAN receiver starts.

The stdout stream will later require a controlled PCM bridge to an explicitly
owned PipeWire target. Direct `pa.sink` is not accepted as fail-closed proof:
the inspected backend does not set a no-move flag. F03-003 must test bridge
format, buffering, target loss, and cleanup in isolated virtual audio before
any LAN advertisement or iPhone test.

## D-021 — Treat Shairport interface configuration as advertisement-only until verified

Shairport Sync 4.3.7 obtains a passive wildcard listener address and binds it;
its `general.interface` setting limits the Avahi advertisement path, not the
socket or firewall. A future supervisor must therefore verify containment and
trusted-LAN policy separately. It must not auto-configure firewall rules or
launch a LAN receiver based on the interface field alone.

## D-022 — Bridge stdout through an explicitly observed owned graph

The future AirPlay PCM path uses a raw S16LE stereo `pw-play` consumer with
`--target=0` and explicit no-autoconnect/no-reconnect/no-fallback properties.
The bridge may link only the two stream ports and two sink ports observed from
the active owned route; it never resolves a default sink or accepts caller
supplied numeric IDs. It checks route and graph ownership before each write and
removes only its own links/process on failure. The current implementation includes the concrete `pw-dump`/`pw-link` adapter;
only isolated virtual-audio validation remains. It never disconnects by stale
IDs after process exit; links must disappear with the owned stream.

## D-023 — Keep AirPlay PCM bridging foreground and stdin-only

The user-facing bridge entrypoint is `airplay bridge`: it accepts raw PCM only
from stdin and exits with the owned `pw-play` process. It does not accept file
paths, start a receiver, create routes, or expose a daemon/API. Session checks
hold the private route lock only for short observations; playback does not hold
that lock indefinitely. The concrete graph adapter parses bounded `pw-dump`
JSON, binds stream ownership to the Popen PID, and uses only freshly observed
numeric ports for `pw-link`.

## D-024 — Do not promote the experimental stereo-loopback mono graph

The DJ-F03-011 candidate remains preserved on its feature branch but is not
accepted for product use. Its virtual graph, ownership checks, channel mapping,
and cleanup passed isolated audit, yet the authorized physical comparison was
negative: the user heard only the Sony substitute on the experimental route,
while a direct G435 control and a later original combine-sink control were
heard successfully on both relevant outputs.

Digital RMS similarity is insufficient to overturn the result because it does
not establish acoustic continuity or identify the fault. The production mono
default therefore remains `module-combine-sink`; no experimental code is to be
merged or made user-facing without a new owner-approved investigation.

## DJ-F04-002 — Explicit mutually exclusive audio inputs

**Decision:** Keep local Debian playback, Bluetooth phone ingress, and
containment-gated AirPlay as three explicit, mutually exclusive session modes.
Do not add automatic source switching or duplicate the dual routing engine.

**Reason:** Bluetooth ingress has real transport evidence but intermittent cuts;
AirPlay remains experimental; silently adopting or mixing sources would weaken
ownership and make failures difficult to attribute.

**Diagnostics:** Use aggregate-only, read-only snapshots for separately labeled
90--120 second comparisons. Record source identity/topology changes,
connectivity, exposed error deltas, and default preservation without storing
PCM, raw logs, MACs, or song metadata. Treat decoder silence padding as a
measurement limitation, not proof of a clean transport.

## DJ-F04-003 — Interpret Bluetooth stability evidence conservatively

**Decision:** Keep the original combine route and BlueZ 5.84 unchanged. Treat
phone-internal, phone-dual, and local-dual results as separate path evidence,
not as proof of a single Bluetooth or PipeWire cause.

**Evidence:** Phone-internal playback was uninterrupted in the owner report;
phone-dual had interference/near-cuts; local-dual was substantially better in
the owner report. Exact route ownership, active links, cleanup, default
preservation, and aggregate ERR coverage were verified in each authorized
control.

**Boundary:** No acoustic synchronization, RF diagnosis, packet-loss count, or
causal attribution follows from these results. F04-004 must first correlate
read-only transport/graph/counter data and test any private buffering hypothesis
in isolation; no blind buffer, codec, Wi-Fi, BlueZ, or system change is allowed.

## DJ-F04-004 — Observe BlueZ transports without acquiring them

**Decision:** Add a separate read-only ObjectManager diagnostic for
`org.bluez.MediaTransport1`; never call `Acquire`, `TryAcquire`, `Release`, or
change transport properties as part of stability evidence.

**Evidence boundary:** BlueZ 5.84 exposes `Device`, `UUID`, `Codec`,
`Configuration`, `State`, optional `Delay`, and `Volume` on the observed
transport interface. Keep only redacted role/state/transition aggregates and
the documented one-tenth-millisecond delay unit. This is transport timing
metadata, not acoustic latency or packet-loss telemetry.

**Selection and coverage refinement:** device roles use explicit exact
`Device1` Alias/Name selectors. A2DP UUIDs remain profile context only and do
not determine application direction. Missing or ambiguous selected devices,
missing transports, missing delay values, and identity replacement remain
unknown/incomplete; they are never represented as zero. The diagnostic uses a
bounded system D-Bus call and separates state, codec, delay, and identity
changes.

## DJ-F04-005 — Treat Bluetooth input loss as an explicit state boundary

**Decision:** Preserve the original combine route and separate Bluetooth input
from local and AirPlay entry paths. A Bluetooth input is not considered
recoverable merely because its Device1 object remains connected: the selected
MediaTransport1 identity must still exist and match the observed stream.

**Evidence boundary:** The recorded phone-active comparison ended after the
phone MediaTransport1 disappeared while Device1 remained connected. This
supports explicit loss detection, not a conclusion about RF, packet loss,
codec failure, or hardware. Delay values remain transport metadata, not
acoustic latency.

**Next design:** F04-006 may add waiting/lost states and bounded, manual
recovery using a fresh exact identity. It must not auto-reconnect, adopt an
unrelated source, or change global BlueZ, codec, Wi-Fi, quantum, or system
settings without separate versioned evidence and authorization.

## DJ-F04-006 — Bluetooth input requires a fresh owned session

**Decision:** Model Bluetooth input as an explicit session with
`waiting`, `active`, `lost`, and `stopped` states. Activation requires a fresh
observation that correlates the selected A2DP transport with the exact
PipeWire source stream, node/object identity, owned route token, and target.
Both A2DP UUIDs remain context; the PipeWire `Stream/Output/Audio` and
`a2dp-source` properties establish source direction. A new manual recovery
receives a new generation and nonce; a stale callback or reused source
identity cannot affect it.

**Safety boundary:** Transport loss or changed ownership stops only the
injected owned route callback. The contract never reconnects, adopts a new
stream, moves a foreign stream, persists private identities, or changes
Bluetooth/PipeWire/system state. Cleanup failure remains lost and typed until
an explicit retry is confirmed. The adapter/session bridge and virtual
integration are deferred to F04-007.

**Audit refinement:** the explicit resolver must provide the opaque Device1
path; a matching Alias/Name is not an identity. The session may begin only
with confirmed ownership of the route it will clean. While pending or active,
cleanup is unconfirmed. Stop operations require the current selection token,
and selection/identity fields are excluded from repr and persistence.

## DJ-F04-007 — Correlate Bluetooth input by exact graph ownership

**Decision:** The adapter accepts no display-label identity as proof. It joins
an explicit Device1 path, one A2DP MediaTransport1 record, and one
PipeWire `Stream/Output/Audio` `a2dp-source` node with exact node/object
identity, owned target/token, route validation, and two exact stereo links.
Missing, ambiguous, stale, foreign, malformed, or extra-link snapshots produce
no observation and never trigger mutation.

**Source boundary:** The future PipeWire reader must join `node.device.id` to
one Device object and compare `api.bluez5.path` with the selected Device1
path. Transport pointers are not D-Bus paths. UUID is context only because
PipeWire swaps local/remote profile meaning. `ConnectProfile`, `move-sink-input`,
auto-reconnect, and fallback changes are outside this unit.

**Raw snapshot boundary:** parse ObjectManager and pw-dump shapes before
creating domain observations. Require one connected Device1, one local 110b
transport, the unique `node.device.id` -> bluez Device -> `api.bluez5.path`
join, exact source/sink identities, typed distinct FL/FR ports, and two active
links. Unknown link state or any ambiguity is invalid. This remains a pure
parser; real WirePlumber autorouting must be proven in a private integration
before physical claims.

**Schema correction:** use the literal raw keys observed in PipeWire 1.4.2:
node `device.id`, Port `info.direction` (fallback to the version-backed
property), and Link `info.state` with explicit input/output node and port IDs.
Do not describe the logical Device join as a literal `node.device.id` key.
Timestamp freshness is a reader concern, not a parser claim.

**Port direction evidence:** the private PipeWire probe used `info.direction`
values `input`/`output`, so the parser normalizes them and cross-checks the
fallback property. The initial schema probe did not negotiate source ports or
prove two-link routing; the later F04-008 private harness supplied that graph
boundary without involving BlueZ or hardware.

## DJ-F04-008 — Keep private integration claims bounded

**Evidence:** The synthetic integration path runs the real parser, adapter,
coordinator, and session against raw-shaped fixtures and proves loss/cleanup/
new-generation behavior. Separately, Dot observed PipeWire 1.4.2/WirePlumber
0.5.8 with disabled hardware/Bluetooth/video, negotiated FL/FR ports and two
active links to an owned null sink, then destroyed the owned sink while the
alternate survived across 22 observations. That run did not execute the
repository parser/coordinator.

**Boundary:** This is a private PipeWire graph/lifecycle result, not a BlueZ
transport or physical Bluetooth result. Device1/MediaTransport1 data is a
fixture, and no real Bluetooth autorouting, physical audio, or synchronization
was tested. No host mutation is allowed.

## DJ-F04-009 — Treat SBC backpressure as diagnosis, not a tunable bitpool

**Evidence:** Dot's owner-authorized controls showed no reported cuts for the
local-to-Sony control, subjective cuts for G435-only, and subjective cuts in
local dual. Temporary level-4 logs during dual playback recorded 36 exact
reduce-bitpool and 48 increase events, with observed SBC parameters 24--53;
these are bitpool events, not bitrate measurements, and reduce logging is
rate-limited around 500 ms.
PipeWire 1.4.2 `media-sink.c` reduces bitpool after a transport flush returns
`-EAGAIN` and discards that packet; this is not a complete loss counter.

**Decision:** Do not invent a per-device SBC rate/bitpool setting or add a
Python AIMD controller disconnected from the native transport. The
`bluez5.default.rate`/`channels` settings are monitor defaults, not a verified
per-device control. Keep the current route unchanged.

**Latency boundary:** `combine.latency-compensate` is a supported
combine-stream delay-buffer option for matching stream latencies, but it does
not recover discarded SBC packets. It was not evaluated here because equal
private null-sink clocks cannot represent the physical transport asymmetry.
Future work must be opt-in, use controlled unequal digital delay, and measure
marker alignment separately from transport loss.
