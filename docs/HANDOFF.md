# F01-006 Handoff

## Purpose

This handoff closes F01 after F01-001 through F01-005 were integrated into
`dev` and `main`. The current MVP exposes discovery, mono/LR routing, status,
and stop through the local CLI. Repository tests use fakes; Dot separately
performed the authorized live validations recorded below.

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

## DJ-F01-001 contract (integrated)

- `AudioOutput` carries an opaque runtime identity, display name, and metadata.
- `RouteRequest` requires exactly two distinct outputs and supports `mono` and
  `lr`; it does not define sample mixing or downmixing.
- `AudioAdapter` discovers outputs and owns start, status, and stop operations
  through an opaque route handle.
- `AudioEngineService` resolves and validates targets before starting and wraps
  adapter lifecycle failures without simulating success.

The contract is integrated. Real routing and hardware evidence remain future
work.


## DJ-F01-002 discovery adapter (integrated)

- Uses only `pactl -f json list sinks` through an injected, timeout-bounded
  runner with `shell=False`.
- Maps sink names to opaque runtime identities and descriptions to safe display
  names; numeric sink indices are ignored.
- Keeps only an explicit metadata allowlist and includes A2DP, HFP, local, and
  other sink profiles without manufacturer assumptions.
- Fails explicitly for command, timeout, JSON, shape, missing-identity, and
  duplicate-identity errors. A successful empty list is valid.
- Discovery is read-only; route lifecycle is implemented separately in
  F01-003 with explicit ownership checks.

F01-002 is integrated. No physical devices, playback, routing, or system
configuration were touched by that work unit.

## F01-002 read-only runtime evidence

Dot ran `AudioEngineService(PipeWireAudioAdapter()).discover_outputs()` in the
Debian user session. It found two distinct outputs: a safe local `Audio output
1` label at `s32le 2ch 48000Hz` without a Bluetooth profile, and `WH-CH520` at
`s16le 2ch 48000Hz` with `bluez5` and `a2dp-sink` metadata. The G435 was not
connected during that observation.

No routing, playback, hardware activation, or system configuration change was
performed. The observation validates read-only discovery only, not dual-output
compatibility, audibility, or synchronization.

## DJ-F01-003 temporary mono route

- Uses `module-combine-sink` with exact `sinks=<identity1>,<identity2>`,
  `channels=2`, and `channel_map=front-left,front-right`; the same stereo signal
  is duplicated to both destinations.
- Uses only a generated `dual_jbl_sound_` sink name and an in-memory opaque
  handle; numeric sink/module IDs are never persisted.
- Revalidates destinations immediately before loading, rejects unsafe identities,
  rejects non-A2DP Bluetooth profiles, and allows local outputs.
- Reads the default sink before/after, verifies exact module ownership and sink
  materialization, rechecks the default after materialization, and cleans only
  unequivocal partial routes. Ambiguous cleanup is reported with only the safe
  generated sink name; polling is finite and bounded.
- Parses the supported three- and four-column `pactl list short modules` forms
  without treating auxiliary lines as module records.
- Dot's authorized live check found the Debian/PipeWire row has the numeric
  module ID, module name, full arguments in column three, and an empty fourth
  usage column. The parser now accepts that exact shape and the hermetic test
  covers start, active status, stop, and cleanup.
- Status requires the owned module, virtual sink, and both destinations. Stop
  verifies unload and supports idempotent known stops.
- `lr` is now implemented in hermetic code as a separate temporary module graph;
  latency, volume, and acoustic synchronization are not implemented.

The implementation is integrated. Dot's authorized live validation
created one temporary mono route on Debian with PipeWire 1.4.2 and BlueZ 5.84,
using Logitech G435 and Sony WH-CH520, both observed as A2DP. A single low-
amplitude 440 Hz synthetic flow ran for 5 seconds through the virtual sink;
the virtual sink and both Bluetooth sinks were RUNNING and `paplay` exited 0.
The route then stopped cleanly, with the module and virtual sink absent and the
original default sink unchanged. No music was played and no persistent system
change was made.

This proves software routing from one source to two A2DP sinks and clean
lifecycle handling on that host. It does not prove audibility, acoustic
synchronization, latency compensation, or compatibility with the unavailable
JBL reference devices. The generated sink name, private indices, MACs, paths,
and other sensitive identifiers are intentionally omitted.

## DJ-F01-004 CLI lifecycle

- `list-sinks` uses the discovery adapter and prints only display name, state,
  and profile; runtime identities and private metadata are not printed.
- `start --mode mono --a <name> --b <name>` resolves both targets once,
  reserves a generated owned sink name, writes pending state before mutation,
  starts the route, and persists active state only after adapter verification.
- `status` and `stop` restore ownership in fresh processes. `stop` is
  idempotent when no record exists or when both owned resources are absent.
- State is temporary under `$XDG_RUNTIME_DIR/dual-jbl-sound/`; there is no
  public `/tmp` fallback, HOME config migration, or reboot persistence.
- State directory/file/lock permissions, runtime-root and dangling-symlink
  rejection, schema/ownership validation, atomic replacement, and non-blocking
  locking on a stable inode are covered by tests.
- GUI/API, volume, latency, and daemon/service work remain out of scope.

F01-004 is integrated in the base branch.

## DJ-F01-005 L/R route

- `start --mode lr --a <left> --b <right>` creates one owned stereo null sink,
  two `module-loopback` modules. Each loopback has explicit `source`/`sink`,
  `channels=1`, `channel_map=mono`, no-move flags, and single-valued
  `source_output_properties`/`sink_input_properties` selecting FL/FR and MONO.
  This fixes both ends and avoids remap-source capture fallback.
- Recovery derives the canonical three-module plan from the generated sink and
  destinations. It rejects altered plans, duplicate resources, foreign modules,
  recycled IDs, and ambiguous partial resources; it cleans only exact observed
  modules.
- The plan follows [module-loopback source](https://raw.githubusercontent.com/PipeWire/pipewire/1.4.2/src/modules/module-protocol-pulse/modules/module-loopback.c), and [module-loopback documentation](https://docs.pipewire.org/1.4/page_module_loopback.html).
- Tests verify exact arguments, fixed targets, fake cross-process recovery,
  rollback, and unchanged default-sink commands. No route or audio was created
  in this work unit; channel isolation, audibility, synchronization, Bluetooth
  behavior, and JBL compatibility remain physically unverified. Dot separately
  validated this three-module graph in an isolated virtual-only PipeWire session:
  the 440/880 Hz FL/FR magnitudes remained below the experimental 3% leakage
  threshold at both virtual destinations, destination disappearance did not
  redirect the other loopback, CLI status/stop recovered cleanly, and temporary
  resources/default state were restored. This is virtual software evidence only,
  not Bluetooth, physical, acoustic, or JBL proof.

Dot's isolated CLI rerun then completed `start --mode lr`, `status ACTIVE`,
duplicate-start rejection, and `stop` with `status STOPPED`; the generated
modules, sink, and private record were absent afterward and the private
default remained unchanged. A destination-removal run reported FAILED, then
stopped cleanly without redirecting the remaining loopback.

### Authorized Bluetooth CLI validation for F01-005

Dot validated the LR entry point on Debian with PipeWire 1.4.2 and BlueZ 5.84,
using Logitech G435 and Sony WH-CH520 as A2DP substitutes. With no prior
session, `start --mode lr` exited 0, `status` reported ACTIVE, and the private
state directory/record had modes 0700/0600. One 12-second non-musical stereo
stream carried 440 Hz on L and 880 Hz on R; the virtual sink and both A2DP
sinks were RUNNING, two loopbacks targeted the intended destinations, three
CLI-owned modules were present, and `paplay` exited 0.

`stop` exited 0, `status` reported STOPPED, the record, virtual sink, and
modules were absent, and the original default sink was unchanged. This does
not establish physical audibility or synchronization; JBL devices remain
pending. No MACs, private IDs, or sink names are recorded.

### Authorized live CLI validation

Dot validated the entry point across independent CLI processes on Debian 13
with BlueZ 5.84. G435 and WH-CH520 were listed as A2DP and no previous session
existed. `start --mode mono` exited 0, `status` reported ACTIVE, and a second
start was rejected without changing the existing session. One non-musical,
low-level 440 Hz synthetic tone ran for 5 seconds with exactly one source
stream directed to the application virtual sink; the virtual sink and both
destinations were RUNNING and `paplay` exited 0.

`stop` exited 0, `status` reported STOPPED, the session record was absent, the
application-owned virtual sink and module were absent, and the original default
sink was unchanged. Directory mode 0700 and record mode 0600 were confirmed.
This does not verify physical audibility or acoustic synchronization; JBL
reference-device compatibility remains pending. Private sink names, MACs,
indices, and paths are intentionally omitted.

## F01 closure and owner approval

F01 acceptance is limited to typed contracts, hermetic error/lifecycle tests,
and an explicitly authorized integrated software route session. The evidence
is sufficient to close the local dual-audio engine phase pending Cristian's
approval. It does not claim physical audibility, acoustic synchronization,
latency compensation, or JBL compatibility. Hardware reference flags remain
open for later validation.

## F02 sequence

1. **F02-001 — volume contracts:** integrated and validated virtually; model
   per-output volume, validate bounds and read/change operations, and keep
   changes acotados to owned routes rather than global defaults.
2. **F02-002 — secure volume persistence/CLI:** integrated; expose explicit
   stream-volume commands and named A/B profiles without
   changing the legacy config or applying profiles automatically.
3. **F02-003 — fixed L/R delay:** integrated;
   persist bounded per-role creation delays without presenting them as measured
   offsets or synchronization.
4. **F02-004 — physical validation handoff:** an authorized microphone baseline
   was inconclusive; controlled retest and physical acceptance remain open.

F03 requires separate authorization. F02 physical acceptance remains open and
must not be inferred from software or virtual tests.

## F03 AirPlay sequence

F03-001 is integrated as a read-only capability probe. F03-002 defines a pure
receiver plan: private config, explicit interface, bounded non-privileged
ports, mandatory password, Avahi discovery, and stdout audio output. It does
not install or start Shairport Sync. F03-003 contains an owned PCM bridge and
read-only `pw-dump` graph adapter; `airplay bridge` targets the exact
route-owned sink through native `pw-play` links and fails closed on target
loss. Dot's authorized isolated virtual validation passed L/R channel
separation, mono stereo duplication, exact link ownership, and cleanup after
EOF and target removal. This is not AirPlay/iPhone/LAN, physical audibility,
synchronization, or JBL evidence. The configured interface must not be
treated as listener or firewall containment; verify the actual network
boundary before any LAN advertisement. A supervisor must stop the bridge
before stopping its route because concurrent inspection can hold the session
lock.

### DJ-F03-004 receiver supervisor

The foreground supervisor mechanism is implemented behind an explicit
containment-gate interface. It is not wired to an effective launch command:
Shairport Sync 4.3.7 binds wildcard sockets, and `general.interface` only
limits Avahi advertisement. Do not treat a hotspot, private subnet, or
interface setting as containment, and do not add a CLI flag that bypasses the
gate.

With a verified gate, the supervisor writes an ephemeral 0700/0600 config,
keeps the password out of argv/logs, launches the receiver with stdout PCM and
independent stderr, waits for initial PCM before creating the owned bridge,
and supervises cancellation, EOF, child failure, route loss, and deterministic
cleanup. Each run has a unique config directory, rechecks gate/route health
during waits, closes owned pipes, and cleans bridge before receiver before
config. It never stops an existing route. The implementation is covered by
fake-process and pipe tests only; no receiver or network listener was started.

### DJ-F03-005 containment preparation

The containment design is pure and read-only by default. It renders one
unique owned nftables `inet` table and input chain with policy accept, four
exact rules for the Shairport TCP/UDP ports, and no flush or changes to other
tables/Avahi. IPv4 accepts require the exact interface, peer source, and local
destination; the same ports are dropped for other paths, including IPv6. The
gate reads the exact table and chain plus `ip -j` interface/address/peer-route
snapshots through fixed absolute commands and revalidates them on each check.

No automatic sudo/root helper, host firewall mutation, LAN listener, or CLI
bypass exists. Dot validated the plan and gate in isolated temporary network
namespaces with nftables 1.1.3: authorized synthetic TCP/UDP traffic passed,
other IPv4/IPv6 paths were dropped, unrelated ports stayed allowed, and an
extra local IPv4 caused the gate to fail closed. This did not involve AirPlay,
the host firewall, or hardware. Before a future authorized run, Cristian must verify the hotspot is
the iPhone hotspot, identify the exact peer/local addresses and interfaces,
confirm the exclusive ports are free, and choose a temporary privileged
firewall mechanism with rollback. Stop the receiver before removing the owned
barrier. No real host containment or AirPlay validation has occurred in this task.
The plan covers only the declared Shairport classic TCP/UDP sockets; any
additional socket must be added explicitly and re-verified.

### DJ-F03-006 streaming performance

Cristian authorized one real hotspot trial using a temporary, hash-verified
Shairport Sync 4.3.7-1 extraction and the temporary firewall guard. The iPhone
connected, 8,458,360 bytes of PCM reached the bridge, both substitute A2DP
outputs were RUNNING, and audibility was confirmed on both outputs. Playback
was intermittent, so the result is partial physical evidence only: it does
not establish continuous playback, synchronization, latency, or general
AirPlay compatibility. The receiver and guard were removed, the route reached
STOPPED, the default output was preserved, and no package was installed.

The observed path now uses bounded PCM batching and periodic rather than
per-microchunk graph validation. The interval is deliberately finite and
fail-closed; it does not allow fallback or sacrifice ownership checks. The
intermittency root cause is unconfirmed and must be measured with synthetic
steady PCM in an isolated virtual PipeWire setup before another physical run.

The current branch also uses a 64 KiB bounded in-memory prebuffer with
backpressure. The producer only reads receiver PCM/stderr; route, graph, and
containment checks stay on the consumer/supervisor thread to avoid session-lock
contention. A virtual run with 300 ms latency on the owned stream showed zero
10 ms-bin gaps, but it is not physical AirPlay proof and does not change the
global default. The 300 ms option is injected only by the isolated
supervisor/benchmark harness; the runtime CLI remains at its existing default.
`OwnedPcmBridge` now exposes a typed 100–1000 ms stream-local constructor
option for that harness injection; no global or F02 latency setting changes.

The next authorized physical retest using that owned-stream setting improved
delivery substantially: 18,776,064 of 18,841,600 PCM bytes reached the bridge,
the bounded queue held 65,536 bytes at intentional cancellation, and the
average delivered rate was 177,122 B/s against 176,400 nominal. Cristian heard
only occasional short interruptions and perceived near-synchrony; neither is a
measurement or acceptance claim. Bluetooth/route error counters were zero and
cleanup preserved STOPPED/default. The virtual 20-second run measured 120/90
ms digital gaps, so zero-cut playback is still unproven.

That isolated comparison is now available: the 10-second baseline sustained
158,365 B/s with approximately 1,320/1,350 ms digital gaps; the optimized
commit sustained 168,373 B/s with 190/190 ms gaps. A 20-second optimized run
sustained 172,372 B/s with 170/180 ms gaps and exact byte counts. These are
virtual measurements, not zero-cut or physical-audibility proof. Removing the
virtual route during streaming failed closed, removed the stream without an
observed fallback, and preserved STOPPED/default state.

As a control, a separate authorized 15-second synthetic tone sent directly to
the native owned local route remained continuous and audible on both substitute
A2DP outputs, with clean STOPPED/default preservation. It bypassed AirPlay and
the supervisor, so it is not an AirPlay acceptance result; it narrows the
current focus to receiver/feeder/supervisor cost or wireless input.

### DJ-F03-007 jitter diagnostics

The branch adds optional aggregate diagnostics with an injected monotonic
clock: input/output bytes, producer read duration, producer queue-full waits,
startup versus post-start consumer waits, empty polls/episodes, queue occupancy
and dequeue totals, and consumer write duration plus actual capacity waits. An
immediately-ready output descriptor is not classified as backpressure. It
retains no PCM, addresses, endpoint names, stderr, or per-block logs. The
producer does not inspect the route or session lock; checks remain on the
consumer thread. These metrics locate observable waiting stages but do not
distinguish intentional receiver idle from packet loss or prove acoustic
interruptions. Empty polls/episodes exclude EOF, producer error, and
cancellation; they may still represent normal waiting, not an acoustic
underrun. The diagnostics clock is injected only for measurement; real
monotonic time remains in prefill deadlines and health checks. Dot completed
the 60-second synthetic protocol in a private PipeWire/WirePlumber virtual
session with two null sinks, no network, receiver, microphone, or hardware.
The continuous 300 ms run had 60.024 s of nominal PCM duration and transferred
exactly 10,588,160 bytes through the PCM input and bridge output; digital
monitors measured gaps separately. Post-start queue waits and empty events were
zero. Queue high-water was 65,536 bytes, maximum producer read 55 ms, and
observed write-capacity wait 58 ms. Only the initial 0.42 s
contained an estimated 100 ms digital-monitor gap; no later gap was observed.

Controlled 150 ms and 800 ms pauses around seconds 20 and 40 (0.950 s total,
without catch-up) preserved exact byte counts. At 300 ms, maximum producer read
was 782 ms, post-start queue wait 194 ms, 3 empty polls in 1 episode,
write-capacity wait 30 ms, and maximum estimated digital gap 460 ms. At 500 ms,
the corresponding values were 767 ms, 201 ms, 4 polls in 1 episode, 21 ms, and
420 ms. These are RAM-monitor estimates in 10 ms bins, not acoustic
measurements; 500 ms is not established as globally better. All runs cleaned
up and preserved STOPPED/default. The instrumentation detected a long input
pause, but does not identify a scheduling, resampling, receiver, network,
Bluetooth, or acoustic root cause. Real AirPlay and physical acceptance remain
separate authorized work.

### DJ-F03-008 physical-diagnostics harness

`tools/airplay_physical_diagnostics.py` is an unprivileged, injected harness
for a future physical trial. Its live API requires an injected object
implementing `NftContainmentGate`; for a real run, the caller must construct a
wrapper that verifies a fresh root-owned nft/network snapshot before returning
true. The repository does not create that root wrapper or provide a bypass:
there is no sudo, nft mutation, or fallback gate. A separate injected session
scope check must prove an exclusive private XDG state directory. The harness
discovers outputs, selects only exact display names, checks both selected
outputs for `device.api=bluez5` and `api.bluez5.profile=a2dp-sink`, starts a
mono route by default (L/R is explicit) through `RouteSessionManager`, and
requires a free session before mutation.

The injected supervisor factory receives the exact owned `BridgeTarget`, an
aggregate `PcmStreamDiagnostics`, a 300/500 ms stream-local latency, and one
random password that the caller can pass into the existing private Shairport
configuration. The password is displayed only through the injected terminal
callback and is never logged or persisted by the harness. Numeric samples with
relative timestamps and input/output deltas are sampled every 2–5 seconds;
PCM, raw logs, addresses, and identities are not stored. Cancellation,
failure, zero-input, and early-EOF outcomes are reported separately; only a
full capture window with output is marked completed, and receiver failures do
not claim cleanup success. Cleanup uses
`RouteSessionManager.stop_owned()` under the session lock and only the route
captured by this harness, then verifies the default sink is unchanged. A
supervisor that does not terminate is not reported as clean; an external
operator must clean its process group before removing the guard.

The command-line entry point intentionally supports only `--dry-run`; live
execution requires dependency injection so an operator cannot bypass the
containment gate. No receiver, audio, network, hardware, microphone, or host
firewall test is automated by the repository for F03-008. A future trial should use a user-provided
or synthetic source, 60 seconds at 300 ms first, 500 ms only for comparison,
manual cut markers, and a separate local-route control.

Cristian later authorized and completed one real hotspot trial on commit
`8d2e78f`, using the official Debian Shairport Sync 4.3.7-1 archive and
temporarily extracted dependencies whose hashes were verified; nothing was
installed. The owner manually operated a temporary nftables guard restricted
to the authorized phone peer and test ports, with a fresh root-owned snapshot
revalidated by the gate. With G435 and WH-CH520 substitutes in mono at 300 ms,
the first attempt produced no PCM and was safely stopped. A second attempt
completed the 60-second capture after the owner supplied a compliant temporary
password: 10,960,896 input bytes, 10,895,360 output bytes, 43 numeric samples,
and approximately 176,400 B/s steady flow. The remaining 65,536 bytes were
prefetch data at planned cancellation. Receiver, route, guard, and default
state were cleaned and preserved. The owner heard both outputs with less
invasive but still present brief cuts; this is not synchronization, acoustic
latency, or root-cause proof. No microphone or recording was used, and no
private addresses, credentials, raw logs, or identities are recorded here.
Post-start samples consistently showed 65,536 bytes current/high-water, zero
queue waits, and zero empty polls or episodes. Producer reads reached 0.857 ms
maximum; full-queue backpressure was 61.586 s over 784 waits. Output-capacity
waiting totaled 7.722 s over 374 waits, with 0.152 s maximum total write time.
These are normal observable backpressure metrics, not proof of audible gaps or
cause; the source may already contain gaps or silence. They rule out observed
prefetch starvation in this run only. No test listener, guard directory, or
receiver process remained after stop. A 60-second local mono synthetic control
is still pending explicit owner authorization.

### DJ-F03-009 single-output control protocol

This unit does not change the product's two-destination route contract or add a
production single-output mode. The control is a temporary, exact single-sink
comparison: native `pw-play` receives S16LE stereo 44.1 kHz PCM and targets one
selected A2DP sink with `node.dont-reconnect=true` and
`node.dont-fallback=true`. `OwnedPcmBridge` remains exclusive to product-owned
routes; the physical single-output trial used an independent diagnostic
pipeline and must not be described as a product route. Any future test-only
target must prove the exact sink, process, FL/FR links, and cleanup. No fallback
by name or default sink is allowed.

The comparable local control was already run directly to WH-CH520 without
AirPlay or the dual route: 60 seconds of low-level 440 Hz synthetic stereo
PCM, 10,584,000 bytes written, exit 0, exact target observed, no cork, default
preserved, and STOPPED cleanup. Cristian reported no cuts. This is a single
output local control only; it proves neither synchronization nor AirPlay
behavior.

The real AirPlay comparison below used an independent diagnostic pipeline,
direct stdout to the exact Sony target, and the owner's AirPlay source rather
than the synthetic local-control source. Its metrics therefore are not an
apples-to-apples performance comparison. No second device should be implied.
The F03-008 dual local control remains pending because a second real device was
not available.

Dot later completed the owner-authorized real single-output AirPlay comparison
using the same temporary containment pattern, official Debian Shairport Sync
4.3.7-1 extracted with verified hashes, stdout PCM, the existing prefetch, and
native `pw-play` directly targeting the exact Sony sink. No virtual route or
second simulated device was used. The 60.059-second run produced 10,731,520
input bytes and 10,649,600 output bytes; the 81,920-byte difference at planned
stop consisted of bounded queue/in-flight data and is not evidence of playback
loss. Post-start queue waits and empty polls were zero; producer maximum read
was 0.415 ms, producer backpressure was 59.931 s over 770 waits, and output
capacity waiting was 56.746 s over 646 calls, with 0.1285 s maximum write
time. The user reported no cuts and adequate volume. These write metrics are
not directly comparable to the dual bridge's independent harness. Cleanup
verified no receiver, guard, listener, or residual route and preserved the
default. The user perceived lower volume when both devices are used; this was
not measured, and no volume or global setting was changed. The result narrows
but does not prove a cause in dual-device scheduling, radio behavior, feeder
differences, or hardware. A second real device is required for the next dual
comparison.

Dot also measured a private digital volume control on the same software base:
two null sinks, a 6-second 440 Hz synthetic stereo tone, and stream-local
300 ms latency. Stable RAM-monitor RMS medians were 1,272.79 for direct A and
B, and 1,272.79 for both outputs of the real mono `module-combine-sink` route;
the measured difference was 0.000 dB at 100% in this isolated graph. Sink and
source-stream volumes remained at 100%, and default/STOPPED cleanup passed.
This rules out an inherent gain division in that virtual 100% path only. It is
not acoustic equality and does not explain possible per-sink/stream policy,
profile, source, or device differences. No gain increase or global setting was
applied. The next diagnostic is a virtual comparison of the existing combine
route against the two-loopback L/R architecture, with equal source, latency,
RMS, and gap measurements, before any second-device retest.

### DJ-F03-010 mono architecture comparison

The comparison design keeps production unchanged and uses two private null
sinks at 48 kHz. Architecture A is the existing `module-combine-sink` route.
Architecture B is experimental: one private stereo `module-null-sink` feeds
two stereo `module-loopback` modules with `source_dont_move=true`,
`sink_dont_move=true`, `remix=no`, explicit FL/FR properties, and no-fallback
properties. Both routes receive the same synthetic 44.1 kHz S16LE stereo source
(440 Hz on L and 880 Hz on R) through stream-local 300 ms `pw-play`. No
production route or default sink is changed.

Dot then completed the requested protocol in two separate private runs with
PipeWire 1.4.2, WirePlumber 0.5.8, PipeWire-Pulse, temporary runtime/config/
state/data paths, isolated DBus addresses, and only two test null sinks. Each
run used 6,000 paced 10 ms blocks of identical 44.1 kHz S16LE stereo PCM,
440 Hz on L, 880 Hz on R, amplitude 1,800, with a doubled-amplitude 100 ms
marker every 5 seconds from 5 through 55 seconds. Both used 300 ms stream-local
latency and retained PCM only in RAM.

The current combine route (A) and experimental null-plus-two-loopbacks route
(B) both transferred exactly 10,584,000 input/output bytes. Wall times were
61.174 s and 61.124 s. Post-start queue waits were approximately 56.306 s and
56.316 s, reflecting the paced source and waits that ended with data, not
underruns. Queue high-water/current was 56,448/0 and 54,684/0 bytes; producer
maximum reads were 15.468/14.718 ms; maximum writes were 109.672/104.114 ms;
capacity waits were zero in both runs. These are pipeline observations, not
acoustic measurements.

Both monitor pairs had zero 10 ms digital gaps in the captured active/steady
windows. Active capture spans were 59,050/59,170 ms for combine and
59,090/59,130 ms for loopbacks, so capture startup/drain differences remain
explicit. RMS L/R medians by destination were combine A 1,273.51/1,270.51,
combine B 1,276.83/1,275.97, loopback A 1,269.02/1,275.48, and loopback B
1,272.63/1,269.62; same-destination channel differences were below 0.6%.
Cross-frequency leakage rounded to 0.0000 in 1-second windows. All 11 markers
were detected on both destinations, with 0 ms drift relative to the first
marker at 10 ms resolution. This demonstrates virtual stereo duplication, not
acoustic synchronization, Bluetooth/radio behavior, or a production winner.
Default, STOPPED state, exact null sinks, private modules, and temporary files
were cleaned. An initial loopback preflight failed safely because ownership
parsing omitted `pulse.module.id`; no audio started, and the corrected run
verified ownership by that property plus source/sink indices. The next
candidate is an opt-in experimental backend only; the production default must
not change without further evidence.

## DJ-F02-001 route volume scope

F02-001 is the first authorized F02 work unit. It adds only typed application
and session-manager operations for playback-stream volume on an active L/R
route. The adapter uses `set-sink-input-volume` on the unique fresh stream
owned by the loopback role, with absolute 0–100% values and readback. It does
not change physical/master sink volume, mute, defaults, mono routes, CLI
commands, or persistent profiles. The ownership check is deliberately
fail-closed, but a sequence of pactl observations and mutation is not atomic;
stream replacement races are detected where possible and reported safely.

F02-001 and F02-002 are integrated in the current base. Dot validated the
operation in a private
PipeWire 1.4.2/WirePlumber 0.5.8 virtual-only session: `start lr` and
`status ACTIVE` succeeded, and fresh-process `RouteSessionManager` reads and
writes changed A and B independently (100/100, 50/100, 0/100, 100/50) while
the other output remained unchanged. Synthetic 440 Hz and 880 Hz tones were
used only to observe digital stream magnitudes; 50% is a Pulse volume curve,
not a claim of half the amplitude. Master volume, mute, and the default were
unchanged. Stop returned 0 and removed the session record and owned resources.
This is virtual playback-stream evidence only: no physical hardware, audibility,
latency, synchronization, or mono-volume behavior was validated. The new CLI
volume commands and persistent profiles are covered by the F02-002 section below.

## DJ-F02-002 CLI and profile scope

The local CLI adds `volume get/set --output a|b --percent N` and explicit
`volume profile save/show/apply --name NAME` commands. Profiles contain only
schema, name, and A/B percentages; they use bounded ASCII names, private 0700
directory/0600 files, atomic writes, a stable local lock, strict schema checks,
and no legacy `config.json` migration. Apply reads the profile before entering
the route lock, then validates the active L/R route and applies both values
under one manager lock. If B fails after A succeeds, attempted outputs are
restored only when the same owned route permits verified writes; otherwise the
command reports that rollback could not be verified. No profile is auto-applied,
and mono volume remains unsupported.

Dot validated this CLI/profile flow in an isolated virtual-only PipeWire
1.4.2/WirePlumber 0.5.8 session with temporary configuration state. Independent
processes rejected missing profiles and unsafe names without creating the
configuration directory, started an L/R route, saved/showed profile `audit`
with 70/25, rejected duplicate save without altering the file, and explicitly
applied the profile after changing the route to 15/90. Directory, file, and
lock permissions were 0700/0600; a legacy `config.json` sentinel was unchanged.
After stopping and starting a new route, PipeWire/WirePlumber restored 15/90
from its own native stream policy rather than auto-applying the named profile;
explicit apply restored 70/25. This is virtual CLI/profile evidence only, not
physical or acoustic validation.

## DJ-F02-003 fixed L/R delay scope

The local CLI accepts `--delay-a-ms` and `--delay-b-ms` on L/R start, with
integer values from 0 through 1000. Zero is omitted from the canonical argv;
non-zero values add `latency_msec=N` only to the corresponding loopback. Mono
rejects non-zero delay before manager creation. The requested pair is stored in
the route record and runtime state, so status, stop, volume, and profile
operations in fresh processes reconstruct the same owned plan. `delay get`
reports requested values only. F02-003 does not adjust live routes, measure
acoustic offsets, calibrate automatically, or promise synchronization; changing
the request requires explicit stop/start.

The PipeWire/Pulse module-loopback creation semantics support the fixed software
delay argument, but backend timing is not an acoustic guarantee. No physical or
real delay measurement was performed by Codex. Dot's authorized virtual
measurement used five synthetic 80 ms pulses per condition and found 0/0 ms at
baseline, +200 ms for A=200/B=0, and -200 ms for A=0/B=200 at 5 ms digital
window resolution. This does not establish acoustic or Bluetooth timing.

Cristian also authorized a Bluetooth transport check with Logitech G435 and
Sony WH-CH520 simultaneous A2DP. A=200/B=0 reached ACTIVE, `delay get` reported
200/0, six low-level synthetic pulses ran through one stereo stream with both
sinks RUNNING, and stop cleaned the route. No physical audibility, acoustic
desynchronization measurement, synchronization guarantee, or JBL validation
was established; F02-004 remains the physical evaluation/closure phase.

## F02-004 deferred acoustic procedure

Repeat only with Cristian's approval in a quiet, controlled environment: obtain
consent, keep the devices equidistant from (not touching) the microphone, and
capture a brief signal in RAM before discarding it. Verify signal-to-noise and
that every event is detectable, repeat the 0/0 baseline, delay only the faster
output, and measure residual offset several times, including after reconnection
if separately authorized. Verify per-output route volume without changing
master volume. Report measurement resolution and uncertainty; do not infer
latency or synchronization when the signal quality is insufficient.

## F10 boundary

F10 is future packaging work. It includes an executable named
`dual-jbl-sound`, a Debian/Ubuntu `.deb` installer, an icon, a `.desktop`
launcher available to the local desktop panel, and installation, upgrade,
uninstallation, and offline tests without manually invoking Python. PyInstaller
or another packager must be evaluated when F10 begins. The resulting package
must document PipeWire, WirePlumber, and BlueZ system dependencies. Nothing in
F10 is implemented by this handoff.

## Validation performed for this change

- Git base refreshed from `origin/dev` at `40b441c0682c29f641e172df2224647cabe0f451`.
- F00 integrated baseline: 13 tests and Ruff passed in the refreshed `.venv`.
- F01-001: `.venv/bin/python -m pytest -q` passed with 30 tests, and
  `.venv/bin/ruff check .` passed.
- F01-002: `.venv/bin/python -m pytest -q` passed with 49 tests, and
  `.venv/bin/ruff check .` passed.
- F01-003: `.venv/bin/python -m pytest -q` passed with 78 tests, and
  `.venv/bin/ruff check .` passed.
- F01-004/F01-005: `.venv/bin/python -m pytest -q` passed with 113 tests, and
  `.venv/bin/ruff check .` passed. Special-file rejection includes FIFO
  records and lock paths without blocking. `git diff --check` passed.
- F02-001/F02-002/F02-003: 184 tests, Ruff, and the 400-line file limit passed
  on the integrated baseline. This handoff changes documentation only.
- F02-004 microphone baseline: the five-event acoustic criterion was not met;
  no offset or compensation was inferred and the RAM-only recording was
  discarded. Route teardown and status cleanup passed.
- `git diff --check` passed. No new dependency or system change is part of the
  task.
- Dot's live route validation passed with the authorized substitute devices;
  physical JBL compatibility, audibility, synchronization, and latency remain
  unproven.

## Owner next action

Review the F02-004 handoff on the integrated `dev`/`main` trees. Keep physical
acceptance open until a controlled acoustic retest is approved and produces
repeatable evidence. F03 requires separate authorization.

## DJ-F03-011 experiment findings — NO-GO

The experimental stereo-loopback mono candidate is intentionally not part of
this `dev`/`main` tree. Its implementation remains preserved on
`feature/DJ-F03-011-experimental-stereo-loopbacks` at `acd3e56` for audit and
reference; no code from that branch is promoted by this handoff.

Dot's isolated virtual audit verified the graph and lifecycle: one stereo null
sink, two stereo loopbacks, exact FL/FR endpoints at both destinations,
`pulse.module.id` ownership, no-fallback/no-reconnect flags, digital channel
mapping, clean loss handling, STOPPED cleanup, and unchanged default sink.

The authorized physical comparison was a NO-GO. With G435 and WH-CH520 both
connected over A2DP, the experimental route ran for 60 seconds and both sinks
were RUNNING, but Cristian heard only Sony. A direct G435 control with the same
kind of synthetic signal was heard continuously, and a later control using the
original combine route was heard on both outputs. A subsequent experimental
volume retry was ambiguous and is not treated as positive evidence. Digital
RMS observations were similar between outputs, but they do not prove
continuity, audibility, synchronization, or a root cause.

Decision: keep `module-combine-sink` as the only product mono implementation;
do not expose, default, merge, or physically retest the experimental topology
without a new explicit decision. No MACs, IPs, ephemeral IDs, raw logs, or
recordings are included.

### DJ-F03-012 latest physical diagnostic

The authorized 1000 ms / 128 KiB AirPlay run completed with cleanup and the
original default preserved, but intermittent cuts remained, perceived roughly
every 7 and 3 seconds after the first 7 seconds. It transferred 10,780,672
input and 10,649,600 output bytes; the 131,072-byte residual queue matched the
configured high-water bound. There were zero startup or post-start queue waits
and empty episodes. Producer maximum wait was 0.1120 s; write maximum was
0.1612 s across 319 waits, with 10.0317 s accumulated. STOPPED cleanup was
verified with no receiver, listener, guard directory, or owned sink remaining.
These metrics do not establish a cause, radio attribution, synchronization, or
improvement from 1000 ms.

The next useful measurement is a read-only, time-correlated collector for the
exact owned PipeWire stream and the extracted Shairport 4.3.7 process: sample
`pw-top`/graph error counters and native receiver statistics at the same
relative timestamps, without storing PCM, raw logs, addresses, or credentials.
This can separate observed AirPlay delivery from PipeWire/BlueZ graph errors,
but cannot prove acoustic gaps or a radio root cause by itself.

### AirPlay backend investigation

The extracted official Shairport Sync 4.3.7 source and Debian binary were
reviewed without starting a receiver. The upstream README describes ALSA and
sndio as the full-timing paths, PulseAudio as usable with less accurate timing,
and stdout/pipe as partial synchronization because downstream processing is
outside Shairport's control. The stdout backend writes raw S16 stereo samples
and exposes no delay/statistics callback. The PulseAudio backend hardcodes
44.1 kHz S16 stereo, requests a 100 ms Pulse buffer, supports `pa.server`,
`pa.application_name`, and `pa.sink` (documented as untested), but its
`pa_stream_connect_playback` flags do not include `PA_STREAM_DONT_MOVE` and it
does not establish product ownership or fail-closed fallback semantics. The
Debian binary exposes `pa` and `stdout` but no native PipeWire backend.

A private PipeWire/PipeWire-Pulse socket was tested with two null sinks and a
`pacat` client as an equivalent Pulse stream. The observed node retained
`target.object` for the owned sink and the requested `node.dont-fallback`,
`node.dont-reconnect`, and `node.dont-move` properties. Removing the owned sink
did not show an immediate move to the other sink in the next graph snapshot.
This probe used no Shairport, network, mDNS, hardware, Bluetooth, microphone,
or host audio. It did not prove long-term stream behavior, timing, cleanup, or
acoustic synchronization; the private WirePlumber policy process was not used
in this quick probe, so policy-dependent behavior remains open.

Decision: retain stdout as the safer current path for exact owned `pw-play`
routing. Treat PulseAudio as a separate, opt-in experiment only after a
collector correlates the exact stream target/state and PipeWire graph counters
under target loss. Do not switch production backends based on this probe.

### PulseAudio target-loss virtual probe with WirePlumber policy

The earlier quick probe was repeated with a private PipeWire 1.4.2,
WirePlumber 0.5.8 `policy` session, private D-Bus, private runtime/config/state
directories, and a private PipeWire-Pulse socket. No ALSA, BlueZ, physical
hardware, network, mDNS, or host audio session was used. Two null sinks were
created; an ordinary `pacat` client was explicitly targeted to the owned sink
and a second sink existed as an alternate.

The real graph showed two active links from the Pulse stream to the owned sink.
The observed stream retained `target.object` for that sink and
`node.dont-fallback=true`, `node.dont-reconnect=true`, and `node.dont-move=true`.
After unloading the owned sink, the stream and links disappeared within a
bounded one-second observation; no link to the alternate sink was observed.
This is stronger than a property-only snapshot and demonstrates the expected
fail-closed behavior for an equivalent Pulse client in this isolated policy
session. It is not Shairport's own PA backend, does not establish long-term
behavior or timing, and does not prove acoustic synchronization.

The isolated policy selected its own `auto_null` default during teardown, so
this run does not qualify as a product default-preservation result. The next
step is still a separate Shairport-PA experiment with exact stream identity and
correlated PipeWire/Shairport counters; no production backend change is
justified.

## DJ-F04-001 Bluetooth input feasibility

F04 is now the active next phase by owner decision; AirPlay remains paused and
must not be deleted or treated as closed. This unit is feasibility and plan
only. No Bluetooth pairing, discovery, profile change, playback, service
restart, system configuration, microphone, or audio test was performed.

### Direction and existing gaps

For an iPhone sending music to Debian, the Debian host must expose the local
Bluetooth A2DP sink role. The expected PipeWire representation after the owner
connects the phone is a dynamic Bluetooth A2DP source stream, not an
`Audio/Sink` monitor. PipeWire 1.4.2 normally exposes it as
`Stream/Output/Audio`; `Audio/Source` requires the explicit
`bluez5.media-source-role=input` behavior. WirePlumber may automatically link
it to the default sink. This is not a Bluetooth microphone and must not be
confused with HFP/HSP. WirePlumber's local roles and the remote phone's role
must be described separately in implementation and diagnostics.

The current adapter discovers playback sinks and the route engine owns output
sinks. It has no input-stream model, no Bluetooth ingress ownership record, no
BlueZ dynamic-node selector, and no lifecycle contract for an ingress link.
The existing route can remain the consumer: a future owned ingress adapter
would select the exact dynamic Bluetooth source stream and connect it to the
route's owned virtual sink, after which existing mono/LR routing would feed the
outputs. The ingress
must use runtime identities, exact observed endpoints, fixed targets, and
bounded ownership state; it must not use the default sink, move another
application stream, or capture a microphone.

### Proposed staged manual validation

1. Read-only preflight: controller powered, pairable/discoverable state
   unchanged, default sink recorded, no active product route, and no unrelated
   stream ownership adopted.
2. Cristian pairs/connects the iPhone manually as an A2DP source without
   starting playback. The application only observes the resulting exact
   Bluetooth device/profile/node class and rejects absent, ambiguous, HFP/HSP,
   default-routed, or fallback representations. If the node appears only after
   playback begins, the owner must explicitly consent to a low-volume test.
3. With one selected output, validate a short low-level source signal through
   an owned ingress and an exact route target. Confirm source/target/link
   ownership, default preservation, and clean stop.
4. Repeat with the existing mono route to both outputs, then L/R only if the
   ingress remains stereo and the route contract is unchanged. Finally remove
   the phone connection or destination and verify fail-closed teardown without
   redirection.

No stage should change pairability, discoverability, trust, BlueZ profiles,
volume, mute, default sink, or services automatically. The user performs any
pairing or OS-level connection step. A phone-to-host A2DP link plus two
host-to-headphone A2DP links creates three radio/codec paths and is a distinct
stress case; it cannot be assumed synchronized or comparable to AirPlay.

### Next implementation boundary

A future F04 implementation should introduce a read-only Bluetooth ingress
adapter and an owned ingress lifecycle before CLI exposure. It should observe
read-only PipeWire graph data, require the exact BlueZ device/profile, node
class, serial, ports, and links, create one fixed-target ingress connection to
the owned route virtual sink, verify both endpoints and anti-fallback properties,
and stop only its own module/stream. It should reject HFP/HSP and any missing
or ambiguous monitor rather than selecting a default or moving user audio.
This remains a proposal, not an implemented contract.

### F04-001 source-model correction

The phone-input model is a dynamic Bluetooth source stream, not a phone
`Audio/Sink` monitor. PipeWire 1.4.2's BlueZ implementation creates the
remote-A2DP source node as `Stream/Output/Audio` by default and can expose
`Audio/Source` only with the explicit `bluez5.media-source-role=input` behavior;
WirePlumber can auto-link that stream to the default sink. The exact source
is the PipeWire/BlueZ device, profile, node class, serial, ports, and observed
links, not a guessed monitor name.

Primary source: PipeWire 1.4.2 `bluez5-device.c` lines 1015-1034 and
`media-source.c` lines 928-935/1766-1767. Pairing remains owner-operated and
read-only graph inspection must happen before routing. If the dynamic node
appears only when playback begins, the owner must explicitly consent to a
low-volume test; abort on default-sink routing, wrong links, ambiguity, or
missing ownership. Do not enable source-role configuration or alter policy in
this feasibility task.

### DJ-F04-001 real Bluetooth source observation

Cristian paired the phone manually and observed three connected Bluetooth
devices. Two remote headphone cards were present as `a2dp-sink` and suspended;
the phone appeared as an `audio-gateway` card. Its active PipeWire node was
`Stream/Output/Audio` with `api.bluez5.profile=a2dp-source` and SBC, and two
active links led to the internal ALSA sink. Cristian confirmed that phone music
was audible on Debian. The dynamic source node disappeared when playback
paused.

With explicit authorization, only the originally observed phone sink-input was
moved to the Sony sink for 30 seconds. It became RUNNING, then the A2DP source
stream disappeared by itself. Music was interrupted and ended; the three
Bluetooth devices stayed connected, the default and volume were unchanged, and
no route or stream remained to restore. No raw private identifiers, audio,
recordings, or complete logs are included. This does not identify RF cause,
codec cause, WirePlumber cause, or prove triple-stream support.

Potential causes to measure separately are BlueZ transport/profile state,
PipeWire node/link errors and xruns, codec/radio state, WirePlumber target and
stream-restore decisions, and source disappearance independent of sink routing.
A safe next control is one phone-to-host A2DP source plus one headphone, with
the second headphone powered off, using only read-only aggregate snapshots from
`pactl -f json`, `pw-dump`, `pw-top`, `wpctl`/WirePlumber metadata, and
Bluetooth card/transport state. Do not capture music, raw logs, private IDs, or
change defaults/configuration.

### Owner-invoked dual-input harness

A temporary unprivileged harness is prepared outside the repository at
`/tmp/djs-bt-dual.o66Y8Y/harness.py` (SHA-256
`9483b1332e0fef1fd4043e75223a6571c05cebba21c21015038b0c61f1377a36`). It is
syntax-checked but has not been run. The owner supplies the two exact output
display names after confirming the phone and both A2DP headphones are
connected. The harness rejects unrelated playback, starts the existing mono
combine route, moves only the observed phone sink-input to the route's owned
virtual sink, and monitors the exact dynamic A2DP source identity, target,
links, and both selected output states for at most 60 seconds. It restores the
source only when the same identity still targets the owned sink, then invokes
exact owned-route cleanup and checks the default sink. It makes no pairing,
profile, volume, mute, default, service, or configuration changes and stores no
PCM, raw logs, MACs, or other private identifiers.

Manual invocation, only after owner preflight:

`/usr/bin/python3 -I -B /tmp/djs-bt-dual.o66Y8Y/harness.py --left "<exact output A>" --right "<exact output B>" --seconds 60`

This is a diagnostic control, not a product ingress implementation or physical
acceptance claim. If the source disappears or ownership changes, it aborts
without adopting another stream.

### F04-001 dual-input observation and software viability notes

The owner-authorized manual control was completed with the original mono
combine route. For 60.3 seconds, the exact phone A2DP source identity and
serial remained observed, two links led to the owned mono sink, both A2DP
outputs were RUNNING, and all three Bluetooth devices were connected. Cleanup
returned the original source target, stopped the route, preserved the default,
and left no owned resources. The owner heard both outputs, with intermittent
cuts; this is a successful transport/routing observation, not proof of
continuous playback, acoustic synchronization, or root cause. BlueZ 5.84 is
retained by owner decision; no upgrade is proposed.

PipeWire 1.4.2 source inspection supports treating the cuts as a buffering or
transport question, not automatically as a routing failure. `media-source.c`
computes a decoder-buffer target from transport timing and `clock.quantum-limit`
and pads a graph buffer with silence when decoded data is short. The installed
`libspa-bluez5.so` exposes `clock.quantum-limit` and
`bluez5.media-source-role`, but no `bluez5.decode-buffer.latency` string was
found; do not apply a property from another PipeWire version. This mechanism
can mask missing packets as silence and cannot recover packets already lost.
The existing `module-combine-sink` source exposes `latency_compensate`, but
that concerns sink timing and is not evidence of Bluetooth packet recovery.

No global or permanent tuning was made. A future experiment may vary only a
private session's quantum/buffering setting, with before/after counters for
source disappearance, PipeWire errors/xruns, transport state and output
continuity. It must distinguish jitter mitigation from packet loss and stop if
the exact source or route changes.

Mobile-app feasibility is not a substitute for the Debian ingress path. Apple's
documented `AVAudioSession` multi-route category supports distinct streams to
multiple outputs, while its `dualRoute` mode lists HFP/input-output capable
secondary routes rather than arbitrary two A2DP outputs; A2DP is documented as
stereo output-only. Android's AOSP combined-audio-routing API is exposed to
privileged apps. Therefore neither platform provides a general, unprivileged
portable two-A2DP application contract for this product:
<https://developer.apple.com/documentation/avfaudio/avaudiosession/multiroute>
<https://developer.apple.com/documentation/avfaudio/avaudiosession/mode-swift.struct/dualroute>
<https://source.android.com/docs/core/audio/combined-audio-routing>.

## DJ-F04-002 Bluetooth stability diagnostics

The product now has an explicit input-selection design, not automatic source
switching:

1. **Local Debian audio** remains the existing local playback path.
2. **Bluetooth ingress** means one exact phone `a2dp-source` stream entering the
   owned route; it is not a microphone and is rejected when absent or ambiguous.
3. **AirPlay** remains the experimental, containment-gated path from F03; it is
   not mixed with Bluetooth ingress.

Only one input mode may be selected for a session. No UI/API selector was added
in this diagnostic unit, and no mode may silently take over another active
stream. The original combine engine and BlueZ 5.84 remain unchanged.

`tools/bluetooth_stability_diagnostics.py` is a read-only aggregate collector.
It samples `pactl` sink/sink-input JSON, `pw-dump`, the connected-device count,
and the default sink through fixed commands. It retains no raw output, PCM,
MACs, names, song metadata, or private identifiers. It reports only samples,
source presence/disappearance and identity changes, target/topology changes,
connected-device and RUNNING-sink ranges, exposed source error-counter deltas,
and default changes. Error counters are only evidence when the backend exposes
them; decoder silence padding can hide missing packets.

Recommended owner-run protocol, 90--120 seconds per case, with no route change
performed by the collector:

- `local-dual`: local Debian synthetic source to the existing dual route;
- `phone-internal`: phone A2DP source to the internal sink;
- `phone-sony`: phone A2DP source to one headphone;
- `phone-dual`: phone A2DP source to the original dual route.

Run cases separately, label them externally, and compare aggregate output only.
Do not infer RF cause, synchronization, or continuity from this tool. If the
collector cannot expose an xrun/error counter, record that limitation rather
than treating zero as proof of clean audio.

### F04-002 audit corrections

The diagnostic now accepts only the four named cases (`local-dual`,
`phone-internal`, `phone-sony`, `phone-dual`) and requires the corresponding
explicit destination count. It validates unique selected sink descriptions,
PipeWire node identities, active link state, and destination node IDs; global
RUNNING-sink and connected-device counts remain context only. Two links to one
sink do not count as dual coverage. Direct exact source-to-one-sink topology
can be verified for the single-output cases; the combine path's intermediate
owned node is not proven by this read-only collector, so `local-dual` and
`phone-dual` remain endpoint-coverage observations rather than end-to-end
verification. Missing, ambiguous, inactive, or wrong-destination topology is
reported as unverified.

`pw-top -b -n 1` is sampled read-only. ERR values are correlated to current
`pw-dump` node IDs plus `object.serial`; positive consecutive deltas are added
only while that identity remains stable. Missing coverage, identity changes, or
counter resets produce `error_delta=null` and `error_coverage=false`, never a
synthetic zero. The tool distinguishes source disappearance from an ambiguous
or unverified source and emits no runtime names, addresses, IDs, or raw output.

## DJ-F04-003 Bluetooth stability findings

Dot completed the owner-authorized physical comparison on the original product
combine route. BlueZ 5.84 remains unchanged. No audio was recorded, and no MAC,
raw logs, song metadata, or private identifiers are retained here.

- **phone-internal:** one iPhone A2DP source, no headphone Bluetooth sinks
  connected, and one ALSA output. The read-only collector ran 90.528 seconds
  with 144 snapshots: one connected device, one RUNNING sink, stable source
  identity/target/default, verified direct topology on every sample, and ERR
  coverage with delta 0. The owner reported uninterrupted playback.
- **phone-dual:** one exact phone source, the original mono combine route, two
  active links to the owned combine sink, both A2DP sinks RUNNING, and three
  Bluetooth devices connected. Over 90.16 seconds and 108 snapshots, source,
  target, sink identities, default, cleanup, and restoration stayed valid; ERR
  coverage was complete with delta 0. The owner heard Sony first, then both
  outputs with interference and near-cuts, with moments perceived as aligned.
- **local-dual:** with the phone disconnected, one local stream was moved
  temporarily through the same mono combine route to both outputs. Over 90.65
  seconds and 108 snapshots, ownership, active route links, cleanup,
  restoration, and default preservation stayed valid; ERR coverage was complete
  with delta 0. The owner heard both outputs with very little perceived loss,
  substantially better than phone-dual. This is not an acoustic measurement.

These observations support a difference between the local source path and the
phone-plus-two-Bluetooth-output load, but do not prove RF, controller, codec,
BlueZ, PipeWire scheduling, saturation, or any single causal mechanism. The
reported cuts were not timed or acoustically measured. Zero ERR delta does not
exclude decoder silence padding or missing packets.

### F04-004 proposed next investigation

Do not increase buffers blindly or change BlueZ, Wi-Fi, codecs, or system
configuration. The next unit should remain read-only or private-session-only:
correlate exact source/transport state, graph changes, `pw-top` counters, and
valid decoder-buffer telemetry where PipeWire 1.4.2 actually exposes it;
compare the local and phone paths with the same aggregate protocol; and use
isolated virtual tests for any private quantum/buffering hypothesis before
considering another physical trial. It must separate jitter mitigation from
packet loss and retain the current fail-closed ownership/cleanup rules.

## DJ-F04-004 BlueZ transport diagnostics

A separate read-only collector is prepared at
`tools/bluez_transport_diagnostics.py`. It calls the official
`org.freedesktop.DBus.ObjectManager.GetManagedObjects` method at the BlueZ
root and reads only `org.bluez.MediaTransport1` properties: `Device`, `UUID`,
`Codec`, `State`, and optional `Delay`. It never calls `Acquire`, `TryAcquire`,
`Release`, connects, disconnects, scans, or changes a property. The byte
`Configuration` property is deliberately not retained or printed.

BlueZ 5.84 was queried read-only while transports were present. The observed
`MediaTransport1` shape included `Device`, `UUID`, `Codec`, `Configuration`,
`State`, `Delay`, and `Volume`; no state was changed. The collector maps only
the documented A2DP UUIDs to redacted `a2dp-source`/`a2dp-sink` roles. `State`
is kept as an aggregate label. `Delay` is reported in BlueZ's documented
one-tenth-millisecond unit, not as acoustic latency or synchronization.

The collector uses the same closed case labels and 90--120 second bound as the
PipeWire diagnostic. It reports state/role counts, transport transitions,
identity replacement, delay coverage/range, and ObjectManager coverage without
object paths, addresses, codec configuration bytes, or raw D-Bus output. It is
separate from the PipeWire collector; correlation is by separately labeled
sample windows and aggregate counts, not by shared private identifiers.

The host query confirmed the interface/property shape, but no physical control
was repeated for F04-004. PipeWire 1.4.2 has no accepted decoder-underrun
counter in this unit; `pw-top`/graph counters remain observational and silence
padding can hide missing packets. Source: <https://kernel.googlesource.com/pub/scm/bluetooth/bluez/%2B/master/doc/org.bluez.MediaTransport.rst>.

### F04-004 selection hardening

The collector requires explicit selectors in the form `phone=<exact Alias or
Name>`, `output-a=<exact Alias or Name>`, and `output-b=<exact Alias or Name>`
for the selected case. It resolves them against `org.bluez.Device1` and
rejects duplicates; a temporarily absent expected device or transport is
reported as missing/unknown rather than becoming a synthetic value. The A2DP
UUID is profile context only and does not infer application direction or
local/remote roles.

Use the system interpreter because `dbus-python` is a host dependency:
`/usr/bin/python3 -I -B tools/bluez_transport_diagnostics.py ...`. The
ObjectManager call is bounded. State transitions, codec changes, delay
changes, and identity replacement are separate aggregates. Delay coverage and
ranges are per selected role and incomplete if any expected role is absent or
lacks `Delay` in any sample.

## DJ-F04-005 Bluetooth transport findings

This document records Dot's already-authorized physical observations from
2/1/2027 ART; no new Bluetooth or audio trial was run for this handoff. The
host remained on BlueZ 5.84. Results are aggregate observations only and do
not establish RF cause, packet loss, acoustic synchronization, or hardware
failure.

- **Local-dual / phone idle control:** over 90.4937 s and 115 valid samples,
  the selected phone transport remained idle while the selected Sony stayed
  active; the G435 was idle for 2 samples and active for 113. The local source
  was linked to the owned combine route, both A2DP sinks were running, ERR
  delta was 0, and state/codec/delay/identity changes were respectively 1/0/0/0.
  Cleanup, original-source restoration, and default preservation succeeded.
  BlueZ delay values are transport metadata: Sony 800 tenths of a millisecond
  (80 ms), G435 0; the zero is not zero physical latency. The phone delay was
  unavailable.
- **Phone active:** the first attempt was stopped before measurement because
  the source acceptance criterion was not met. A second 11.9247 s run had 15
  valid samples, an exact phone-to-owned-combine stream with two active links,
  both sinks running, and ERR delta 0. Phone and Sony were active throughout;
  the G435 changed from idle to active. There was one state change and one
  delay change, with no codec or identity change during valid samples. Phone
  delay ranged from 4226 to 4252 tenths of a millisecond (422.6--425.2 ms),
  Sony remained 800, and G435 reported 0. The run ended when the phone
  identity changed and its transport disappeared; the phone remained connected
  as a Device1 object, but no phone MediaTransport1 remained. The route was
  cleaned and the default was preserved. `restored_original` was false because
  the source had already disappeared, not because another source was adopted.

The owner first heard only Sony and later confirmed both outputs. The active
case therefore shows a reproducible transport/source-loss boundary during
coexistence, but not its cause. No automatic reconnection or source adoption
should be added.

### F04-006 proposal

Design an explicit Bluetooth input state machine with a non-reusable transport
identity, `waiting`/`active`/`lost` states, bounded manual recovery, and exact
cleanup of only the owned route. On transport loss, stop or hold the owned
input path and require a fresh explicit selection before recovery; never move
or reconnect an unrelated source. Keep local, Bluetooth, and AirPlay inputs as
separate mutually exclusive entry paths. Potential software work is limited
to controlled recovery and route-local settings proven on this Debian/BlueZ
version; it must not claim to recover lost packets or introduce global codec,
Wi-Fi, BlueZ, or quantum changes without versioned evidence.

## DJ-F04-006 Bluetooth input session contract

Implemented a pure, infrastructure-independent session state machine in
`src/dual_jbl_sound/bluetooth_input.py`. It exposes `waiting`, `active`,
`lost`, and `stopped` states and accepts only fresh observations that match
the explicit device selector, an A2DP transport UUID, exact in-memory
Device1/MediaTransport1 identity, PipeWire object serial and node identity,
owned route token, exact target identity, active transport/stream, and session
ownership. Both A2DP UUID contexts are accepted; direction comes from the
explicit PipeWire `a2dp-source` stream observation, not UUID inference.

A new selection receives a new generation and nonce. A stale callback is
ignored; a previously used source identity cannot activate a later selection.
Loss or ownership mismatch stops only the injected owned-route callback and
never adopts a replacement stream. Cleanup failure remains `lost` and is
surfaced as a typed error until an explicit retry succeeds. The module does
not connect, move, reconnect, persist, or log Bluetooth/PipeWire identities;
it is ready for the private adapter/session bridge planned for F04-007.

The contract is based on the read-only BlueZ 5.84 `MediaTransport1` and
`Device1` interfaces and PipeWire 1.4.2's dynamic Bluetooth source behavior:
<https://github.com/bluez/bluez/blob/5.84/doc/org.bluez.MediaTransport.rst>,
<https://github.com/bluez/bluez/blob/5.84/doc/org.bluez.Device.rst>, and
<https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/bluez5/bluez5-device.c>.
No physical or system integration was performed in this unit.

### F04-006 audit correction

The selection now carries the resolver-confirmed opaque Device1 path in
memory; matching a display label alone is insufficient. The route owner must
pass `route_owned=True` before a Bluetooth session can enter `waiting`, so
`cleanup_confirmed` is false while that owned route is pending or active. A
new generation requires a different nonce, and `stop(selection)` requires the
current selection object, preventing stale cleanup callbacks from affecting a
new session. Sensitive selection and identity fields use non-revealing
`repr` behavior and are never serialized.

## DJ-F04-007 Bluetooth input adapter

Added a read-only adapter in `src/dual_jbl_sound/bluetooth_input_adapter.py`.
It accepts injected BlueZ `MediaTransport1` records and PipeWire source graph
records and emits the F04-006 domain observation only when all joins are exact:
selected Device1 path, one A2DP transport, `Stream/Output/Audio` with
`a2dp-source`, node/object identity, exact owned target and route token, route
validator approval, and exactly two stereo stream-to-sink links. Missing,
ambiguous, stale, malformed, foreign, or extra-link data returns no
observation or a safe typed adapter error; no source is adopted.

The future real reader should join PipeWire's `node.device.id` to its unique
Device object and require `api.bluez5.path` to equal the selected Device1 path.
It must not compare the BlueZ transport pointer with a D-Bus path. This is
based on the PipeWire/WirePlumber 1.4.2/0.5.8 source behavior:
<https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/bluez5/bluez5-device.c#L602-L624>,
<https://github.com/PipeWire/wireplumber/blob/0.5.8/src/scripts/monitors/bluez.lua#L216-L274>,
<https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/bluez5/bluez5-dbus.c#L1586-L1630>.
A2DP UUID remains context because PipeWire swaps local/remote profile meaning;
`Device1.ConnectProfile` is deliberately not called.

The coordinator converts read-only absence/errors into F04-006 loss handling
and delegates cleanup only through the current owned session token. Tests use
synthetic providers and exact graph fixtures. No host PipeWire, BlueZ, route,
network, or hardware integration was run; no fail-closed claim is made for
WirePlumber autorouting until F04-008 supplies a private integration test.

### F04-007 raw snapshot parser

Added `src/dual_jbl_sound/bluetooth_input_snapshot.py`, a pure parser and
raw-reader adapter. It requires a connected selected Device1, exactly one
MediaTransport1 whose local UUID is 110b, and a fresh pw-dump-shaped graph.
The graph join is `node.device.id` -> one Device with `device.api=bluez5` and
`api.bluez5.path` equal to the selected Device1 path. It then requires one
`Stream/Output/Audio` node with `a2dp-source`, typed node/object identities,
the trusted owned sink name/id/serial, distinct FL/FR ports, and exactly two
links whose observed state is `active`. Duplicate nodes, ports, missing or
stale joins, inactive/unknown links, and extra destinations are rejected.

This parser is exercised with raw-shaped synthetic fixtures and never runs a
host command. At the time of F04-007 implementation, private integration was
not yet run; the later F04-008 harness is documented below. WirePlumber
autorouting and physical Bluetooth fail-closed behavior remain unverified. The
future reader must preserve the same join and never compare a
BlueZ transport pointer to a D-Bus path.

### F04-007 raw-shape correction

The parser now follows the observed PipeWire 1.4.2 JSON shape: the node
property is literal `device.id` (the earlier `node.device.id` wording was only
logical join notation); Device uniqueness requires its object ID and typed
`object.serial`. Ports read `info.direction` with the version-backed
`props.port.direction` fallback, while links read `info.state` and
`output-port-id`/`input-port-id` plus output/input node IDs. Link state must be
exactly `active` and endpoints must match the source and trusted sink nodes.
BlueZ `Connected` accepts builtin or normalized dbus-python Boolean values.
No time sequencing is claimed by this parser; freshness remains the reader's
responsibility.

The private PipeWire/WirePlumber integration requested for this unit was not
run. The raw-shape evidence is covered by synthetic fixtures labelled as a
surrogate, not by host playback or physical Bluetooth.

### F04-007 Port direction correction and private probe limit

PipeWire 1.4.2 private schema probing observed `Port.info.direction` as
`input`/`output`; the parser now normalizes those to the internal `in`/`out`
forms and rejects disagreement with the version-backed `props.port.direction`
fallback. The probe used only a private server, unique sockets, invalid buses,
dummy/null sinks, and synthetic `pw-play`; it did not involve BlueZ,
WirePlumber policy, Bluetooth, or the host session. It confirmed schema
behavior only. Source ports were not negotiated, so no owned two-link
validation was claimed. F04-008 must validate negotiated ports with an
explicit private policy before any real integration.

## DJ-F04-008 private integration boundary

Added `tests/test_bluetooth_private_integration.py` as a reproducible,
read-only synthetic surrogate. It feeds raw-shaped Device1/MediaTransport1
and pw-dump snapshots through the real F04-007 parser, coordinator, and
F04-006 session. The test proves exact active FL/FR ownership, source loss,
cleanup of only the owned route, and recovery only after a new transport path,
route token, generation, and nonce. It does not pretend that the synthetic
Device/transport is a real BlueZ device.

A separate Dot-run observation used PipeWire 1.4.2 and WirePlumber 0.5.8 with
private runtime/config directories, invalid D-Bus buses, and
hardware/Bluetooth/video disabled. It negotiated real FL/FR ports for a
synthetic `pw-play` stream and two active links to the exact owned null sink;
the alternate null sink survived owned-sink destruction across 22 observations.
Cleanup was confirmed. This observation did not execute the repository parser
or coordinator; the repository's 360 tests remain hermetic parser/session
coverage. Only Device1/MediaTransport1 identity was a fixture in the isolated
observation (no BlueZ connection).

This validates the private graph/lifecycle boundary, not Bluetooth transport,
WirePlumber Bluetooth autorouting, physical audio, or synchronization.

## DJ-F04-009 SBC congestion findings

Dot's owner-authorized read-only comparison used BlueZ 5.84, PipeWire 1.4.2,
WirePlumber 0.5.8, and SBC. The local-to-Sony control ran for 180.2 s with no
user-reported cuts; G435-only had subjective cuts; local dual through the
original combine route ran for 180.3 s and had subjective cuts every 2--3 s.
All route cleanup, source restoration, and default preservation checks passed.
The Wi-Fi link remained stable at 5745 MHz (5 GHz) in all three comparisons;
the user also reported no cuts when G435 played directly from the iPhone, but
that direct-control duration was not measured.

| Case | Duration / samples | Aggregated observation | User report |
| --- | --- | --- | --- |
| Sony only | 180.2 s / 319 | 319 transport-active, 317 sink-RUNNING, 2 IDLE, ERR delta 0 | No cuts |
| G435 only | 180.5 s / 319 | 319 transport-active/RUNNING, ERR delta 0 | Subjective microcuts |
| Local dual combine | 180.3 s / 305 | Exact source route; 303 RUNNING and 304 active transport samples per output, ERR delta 0 | Cuts every 2--3 s |

The table combines read-only counters with subjective listening and does not
prove radio, hardware, or scheduling causality.

During a separate 45.4 s dual run, temporary WirePlumber logging level 4
recorded 36 exact `media-sink.c` reduce-bitpool events (18 per anonymous
instance) and 48 increase events, with observed SBC parameters 24--53. These
are bitpool events, not bitrate measurements. The reduce log is rate-limited
to roughly 500 ms and detailed logging can add overhead.
The level was restored to 2 and the route was cleaned. This is evidence of
backpressure reaching the SBC sink's rate-control branch, not a packet-loss
counter or proof of RF, hardware, or acoustic causality. PipeWire 1.4.2's
`media-sink.c` discards the packet when the transport flush returns `-EAGAIN`;
the logs therefore do not establish the total number of lost packets.

The exact source is
<https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/bluez5/media-sink.c#L824-L846>.
No supported per-device bitpool knob was found. `bluez5.default.rate` and
`bluez5.default.channels` are monitor defaults, not a per-device congestion
control, and changing route PCM rate would not change the negotiated SBC rate.
See the versioned PipeWire properties source at
<https://github.com/PipeWire/pipewire/blob/1.4.2/doc/dox/config/pipewire-props.7.md>
and the SBC codec implementation at
<https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/bluez5/a2dp-codec-sbc.c>.

PipeWire 1.4.2's combine-stream module does expose
`combine.latency-compensate`, described as delay buffers that match stream
latencies. It is a synchronization/delay mechanism, not a repair for SBC
`-EAGAIN` drops. The current product route remains unchanged; no virtual
latency-compensation comparison was run in this unit because the isolated
null-sink graph has no independent transport latency to compensate. A future
opt-in test must compare `false` versus `true` with a controlled unequal delay
and measure digital marker alignment, without presenting it as packet-loss
mitigation. Source:
<https://github.com/PipeWire/pipewire/blob/1.4.2/src/modules/module-combine-stream.c#L2242-L2254>.
