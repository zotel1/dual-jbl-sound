# Project Status

## Current phase

**F03-003 — owned PCM bridge contract: no system runtime.** F00-001 through
F00-004 and F01-001 through F01-005 are integrated in `dev`. The local CLI now
supports discovery, mono duplication, L/R channel routing, status, stop, and
private cross-process recovery. F02-001 route-stream volume is integrated; F02-002 adds explicit CLI operations
and named profiles; F02-003 adds bounded fixed delay requests at route creation.
F02-004 documents the deferred physical acceptance retest. Physical audibility,
synchronization, and JBL compatibility remain open.

F03-001 adds only a read-only capability probe for an already-installed
`shairport-sync`. It does not install packages, start a receiver, publish mDNS,
open ports, or claim AirPlay 1/2 compatibility.

## DJ-F03-002 receiver plan

Dot verified the official Debian Trixie candidate `shairport-sync 4.3.7-1` in
temporary extracted files only; the package was not installed and its postinst
was not executed. Read-only `--version` and `--help` reported PulseAudio,
stdout, pipe, dummy, and Avahi backends. This remains classic AirPlay 1
candidate evidence, not an AirPlay 2 claim.

The pure plan model validates a safe ASCII announcement name and interface,
mandatory strong password, RTSP port 1024–65535, and bounded UDP base/range of 10–32 without overflow. Its allowlist renders stereo `stdout` output with Avahi and
builds only `shairport-sync -c <private-config> -o stdout`; secrets never enter
argv. No filesystem writer, supervisor, receiver, mDNS advertisement, or network
listener exists yet; the PipeWire bridge is foreground-only and not a receiver. The configured interface is not a
listener or firewall boundary: Shairport Sync 4.3.7 binds wildcard sockets and
uses `general.interface` only to limit mDNS advertisement. Containment must be
verified before LAN advertisement.

The inspected PulseAudio backend accepts `pa.sink` but does not establish a
no-fallback guarantee. F03-003 must therefore test a controlled stdout PCM
bridge to an owned target, target loss, buffering, cleanup, and no fallback in
isolated virtual audio before any trusted-LAN/iPhone validation.

## DJ-F03-003 owned PCM bridge

The bridge contract accepts only S16LE stereo frames at 44.1 kHz from a
`BinaryIO` source and builds a fixed `pw-play` argv targeting the exact
route-owned sink name, with `node.dont-reconnect=true` and
`node.dont-fallback=true`. It validates an ACTIVE owned route before process
creation, observes exact stream/sink ports and client PID/UID through the
concrete graph adapter, waits for exactly two native FL/FR links, checks the
graph before each write, and terminates its own process while verifying that
its stream and links disappear on EOF, truncation, target loss, or failure.

The concrete adapter uses bounded read-only `pw-dump` JSON inspection; it does
not mutate links with `pw-link`. The `airplay bridge` command is a foreground
stdin entrypoint. It does not create routes, open sockets, store audio, or
start an AirPlay receiver.

Dot's authorized isolated virtual validation on PipeWire 1.4.2 and
WirePlumber 0.5.8 passed for both L/R and mono: synthetic 440/880 Hz stereo
PCM reached the exact virtual destinations with the expected channel
separation or duplication, the bridge exited cleanly, and owned resources
were removed. Removing the private target caused a safe failure with no
observed fallback to another sink; a later stop completed cleanly and the
default remained unchanged. This is virtual PCM evidence only, not AirPlay,
iPhone, LAN, physical audibility, synchronization, or JBL validation. A
concurrent route stop can encounter the bridge's inspection lock; supervisors
must stop the bridge before stopping its route. Atomicity against external
changes is not claimed.

## DJ-F03-004 receiver supervisor

The supervisor mechanism is implemented behind an explicit containment gate,
but no effective launch gate is currently provided because Shairport Sync
4.3.7 listens on wildcard TCP sockets; `general.interface` limits Avahi
announcement only. The supervisor therefore cannot be launched from the CLI
or bypassed by a user-supplied flag until the actual network boundary is
verified.

When injected with a verified gate, it materializes the allowlisted receiver
configuration under a private runtime directory (0700/0600), keeps the
password out of argv and diagnostics, starts Shairport with stdout PCM and
separate bounded stderr, waits for initial PCM before starting the owned
PipeWire bridge, and handles cancellation, EOF, child failure, route loss, and
cleanup of only its own children. Each execution receives a unique config
directory and cleanup runs in bridge, receiver, then config order without
overwriting pre-existing files. Gate and route health are rechecked during
waits; it does not stop an existing route.

Tests use fake processes, pipes, config directories, and bridges only. No
receiver, mDNS advertisement, listener, LAN traffic, hardware, or service was
started. A future validation must establish containment independently, then
test on the trusted hotspot before any iPhone or AirPlay acceptance claim.

## DJ-F03-005 AirPlay containment preparation

This work adds only a pure nftables `inet` table/chain plan and a read-only
gate. The plan accepts Shairport's exclusive TCP/UDP ports only on the exact
operator-selected IPv4 interface/source/destination and drops those same ports
for every other path, including IPv6; it does not touch 5353/Avahi, flush any
rules, or modify another table. The reader uses fixed absolute read-only
`nft -j list table`, `ip -j address show`, and `ip -j route get` commands with
bounded timeouts and fails closed on malformed, incomplete, or non-exact
snapshots. The gate revalidates the firewall and peer route on every check and
must remain active until the receiver is stopped.

No host nft command, network listener, mDNS, firewall change, hotspot, or
hardware test was executed. Dot additionally validated the rendered plan and
read-only gate inside isolated temporary network namespaces with nftables
1.1.3: the exact peer TCP/UDP ports passed, other IPv4/IPv6 paths were
dropped, unrelated ports remained allowed, and the gate rejected an extra
local IPv4 until it was removed. This was synthetic namespace traffic, not
AirPlay or physical audio. The owner must independently verify the iPhone hotspot,
peer IPv4, local interface/address, free exclusive ports, and any IPv6 state
before an authorized temporary firewall operation. The plan does not claim
atomicity against external firewall changes or prove that the peer is an
iPhone; those are operator checks. It covers only the declared Shairport
classic TCP/UDP sockets; any additional receiver socket requires an explicit
plan update and a new gate review.

## DJ-F03-006 AirPlay streaming performance

An owner-authorized hotspot trial partially validated the complete path with
temporary, hash-verified Debian Shairport Sync 4.3.7-1, the temporary nftables
guard, and the substitute A2DP devices. The iPhone discovered and connected to
the receiver, PCM reached the bridge, both sinks were RUNNING, and Cristian
confirmed audibility on both outputs. The stream was intermittent rather than
continuous, so this is not acceptance of fluency, synchronization, latency,
or general AirPlay compatibility. Cleanup succeeded: receiver and temporary
guard were removed, the route became STOPPED, and the default output stayed
unchanged. No package was installed.

The current performance work batches bounded PCM writes and reduces redundant
graph/route inspections while retaining periodic containment, process,
ownership, and no-fallback checks. The likely overhead from repeated graph
scans is a hypothesis to measure, not a confirmed root cause; Wi-Fi, receiver,
PipeWire, and Bluetooth contributions remain open.

The latest design adds a 64 KiB in-memory prebuffer with backpressure. Only
the consumer/supervisor thread performs route, graph, and containment checks;
the producer only reads receiver PCM and stderr. A separate virtual run with
300 ms latency on the owned `pw-play` stream observed zero digital gaps in the
10 ms bins, but this is not physical AirPlay proof and is not a global latency
setting.
The runtime CLI keeps its default latency unchanged; the 300 ms value is
currently injected only by the isolated supervisor/benchmark harness.
The bridge now exposes a typed 100–1000 ms stream-local constructor option for
that injection; the runtime CLI still preserves its previous argv/default.

On an owner-authorized physical retest with that stream-local 300 ms setting,
the receiver delivered 18,776,064 of 18,841,600 received PCM bytes, with a
bounded 65,536-byte queue at intentional cancellation and an average delivered
rate of 177,122 B/s versus 176,400 nominal. The owner reported only occasional
near-underruns and perceived near-synchrony; this is improved but not proof of
continuous playback or measured synchronization. Bluetooth and route error
counters were zero, and cleanup preserved STOPPED/default with no receiver or
temporary guard remaining. The virtual run on the same revision measured
120/90 ms digital gaps at 300 ms stream latency, not zero gaps.

Dot's isolated virtual PipeWire comparison improved the 10-second run from
158,365 B/s to 168,373 B/s and reduced observed digital monitor gaps from
approximately 1,320/1,350 ms to 190/190 ms. A 20-second run reached 172,372
B/s with 170/180 ms gaps and exact byte counts. This is synthetic virtual
evidence, not proof of zero cuts or physical smoothness. Route-loss testing
still failed closed, removed the stream, observed no fallback link, and left
the route STOPPED/default unchanged.

An additional authorized control test sent a 15-second synthetic tone directly
through the native owned local route, without AirPlay or the supervisor; both
A2DP outputs remained audible and continuous, then cleanup preserved STOPPED
and the default output. This isolates the current AirPlay feeder/receiver path
as the remaining performance focus, without proving synchronization or a
single root cause.

DJ-F03-007 adds optional in-memory diagnostics only: producer/consumer bytes,
producer read timing, producer queue-full waits, startup versus post-start
consumer waits, empty polls/episodes, queue occupancy/dequeue totals, and
consumer write timing plus observed capacity waits, and current queue
occupancy. A readiness check that is immediately ready is not counted as
backpressure. Empty polls/episodes are only recorded while waiting for active
input; EOF, error, and cancellation are not starvation events. The clock is
injectable for deterministic measurement tests, not for fail-closed timeouts or
health checks. No samples, endpoint identities, stderr, or per-block logs are
retained. These aggregates locate where waiting occurred, but cannot tell
intentional receiver idle from packet loss or prove acoustic gaps. Dot completed
the isolated comparison in a private PipeWire/WirePlumber session with two null
sinks and synthetic 44.1 kHz S16LE stereo PCM. The continuous 300 ms run had
60.024 s of nominal PCM duration and transferred exactly 10,588,160 bytes
through the PCM input and bridge output; digital monitors measured gaps
separately. Post-start queue waits and empty events were zero. Maximum producer
read was 55 ms, write-capacity wait 58 ms, and only an initial estimated 100 ms
digital-monitor gap appeared. With controlled 150 ms and 800 ms pauses (0.950 s
total), 300 ms produced 782 ms maximum producer read, 194 ms post-start queue
wait, 3 empty polls in 1 episode, 30 ms write-capacity wait, and 460 ms maximum
estimated monitor gap. The 500 ms run produced 767 ms, 201 ms, 4 polls in 1
episode, 21 ms, and 420 ms, respectively; both retained exact byte counts.

This was a private virtual/RAM-monitor test, not AirPlay, Bluetooth, acoustic,
microphone, or hardware validation. Gap estimates use 10 ms digital bins and
cannot identify a root cause or establish that 500 ms is globally better. All
resources were cleaned up and STOPPED/default state was preserved. Real AirPlay
testing and physical acceptance remain separately authorized work.

DJ-F03-008 adds only `tools/airplay_physical_diagnostics.py`, an unprivileged
injected harness for a future physical AirPlay trial. It requires an injected
containment-gate implementation whose real caller verifies a fresh root-owned
nft/network snapshot, plus an exclusive private session-scope check. It uses
exact display-name selection for two confirmed A2DP outputs, defaults to a
mono route (L/R is explicit), starts through `RouteSessionManager`, samples
numeric PCM aggregates with timestamps/deltas every 2–5 seconds, displays a
generated password only through an injected terminal callback, and calls
`stop_owned()` under the session lock before checking the default sink.
Cancellation, failure, no-audio, and early-EOF outcomes remain distinct; a
receiver failure does not claim cleanup success. The CLI is
dry-run only; live dependencies must be injected. No receiver, audio, network,
firewall, microphone, or hardware test is automated by the repository.

An owner-authorized real hotspot trial was subsequently completed on
`8d2e78f` with the official Debian Shairport Sync 4.3.7-1 archive extracted
temporarily and hash-verified, without installation. A manually operated,
temporary nftables guard restricted the authorized peer and test ports and was
revalidated through a fresh root-owned snapshot. With G435 and WH-CH520
substitutes, mono mode, and 300 ms stream-local latency, the first attempt had
no PCM and stopped safely; the second completed 60 seconds after a compliant
temporary password was entered. It transferred 10,960,896 input bytes and
10,895,360 output bytes, with 43 samples and approximately 176,400 B/s steady
flow. Both outputs were reported audible by the owner, but brief cuts remained.
This does not establish synchronization, acoustic latency, or a root cause.
Post-start samples showed 65,536 bytes current/high-water, zero queue waits and
empty polls/episodes, 0.857 ms maximum producer read, 61.586 s of producer
full-queue waiting across 784 calls, and 7.722 s of output-capacity waiting
across 374 calls; maximum total write time was 0.152 s. These metrics are
normal backpressure observations, not proof of audible gaps or cause; they rule
out only observed prefetch starvation in this run. Cleanup preserved
STOPPED/default state, with no test listener, guard directory, receiver, mic,
or recording remaining. A 60-second local mono synthetic control awaits owner
authorization.

## DJ-F03-009 single-output control

DJ-F03-009 compared AirPlay to one exact A2DP sink without changing the
product's two-destination contract. Native `pw-play` received the diagnostic
PCM and targeted only the selected sink with no-reconnect/no-fallback
properties. The physical trial used an independent diagnostic pipeline;
`OwnedPcmBridge` remains exclusive to product-owned routes and was not used to
claim ownership of a physical sink. The target, process, links, route loss, and
cleanup were checked without fallback to the default sink.

The local control was already validated directly to WH-CH520, without AirPlay
or a dual route: 60 seconds, 10,584,000 bytes written, exact target, exit 0,
no cork, STOPPED cleanup, and default preserved. Cristian reported no cuts.
This is a single-output control and not evidence of AirPlay or synchronization.

The owner-authorized single-output AirPlay comparison was subsequently run
directly to the exact Sony sink with the same temporary containment pattern,
Shairport Sync 4.3.7-1 extracted and hash-verified, 64 KiB prefetch, and 300 ms
stream-local latency. No virtual route or second simulated device was used.
The 60.059-second run transferred 10,731,520 input bytes and 10,649,600 output
bytes; the 81,920-byte difference at planned stop was bounded queue/in-flight
data, not evidence of playback loss. Post-start queue waits and empty polls
were zero, producer max read was 0.415 ms, producer backpressure was 59.931 s
over 770 waits, and output-capacity waiting was 56.746 s over 646 calls.
Cristian reported no cuts and adequate volume. These metrics are not directly
comparable to the dual bridge harness. Cleanup removed receiver, guard,
listener, and route resources and preserved the default. A subjective lower
volume when both devices are used remains unmeasured; no volume/global setting
was changed. This narrows the hypothesis space but does not establish a cause
or synchronization. The local control used a synthetic tone while AirPlay used
the owner's source, so they are not an apples-to-apples source comparison. The
F03-008 dual local control remains pending because a second real device was
unavailable.

An additional private digital volume control on software base `6126c4a` used
two null sinks, a 6-second 440 Hz S16LE stereo tone, and 300 ms stream-local
latency. Stable RAM-monitor RMS medians were 1,272.79 for direct A and B and
1,272.79 for both outputs of the real mono `module-combine-sink` route, a
0.000 dB difference at 100% in that virtual graph. Sink/source-stream volumes
were 100%, default was preserved, and STOPPED cleanup passed. This does not
establish acoustic equality or explain the user's two-device volume perception;
per-sink/stream policy, profiles, source, and device behavior remain open. No
gain or global setting was changed. The next step is a virtual combine-versus-
two-loopback comparison with matched RMS/gap/latency controls before another
dual-device trial.

## DJ-F03-010 mono architecture comparison

Production remains unchanged. The planned virtual comparison uses two private
48 kHz null sinks and the same synthetic 44.1 kHz stereo source (440 Hz L,
880 Hz R) at 300 ms: the current `module-combine-sink` route versus one stereo
null sink feeding two stereo loopbacks with both endpoints fixed, `remix=no`,
explicit FL/FR properties, and no fallback. The two-loopback path is
experimental and does not replace the product route.

Dot completed two separate private runs with isolated runtime/config/state/data
paths, separate DBus addresses, PipeWire 1.4.2, WirePlumber 0.5.8,
PipeWire-Pulse, and only the two test null sinks. Each used 6,000 paced 10 ms
blocks of identical 44.1 kHz S16LE stereo PCM (440 Hz L, 880 Hz R, amplitude
1,800), 100 ms doubled-amplitude markers every 5 seconds from 5 through 55 s,
and 300 ms stream-local latency. Both routes transferred exactly 10,584,000
input/output bytes; wall times were 61.174/61.124 s. Post-start waits were
56.306/56.316 s and ended with data, not underruns. Queue high-water/current
was 56,448/0 and 54,684/0 bytes, producer max read 15.468/14.718 ms, maximum
write 109.672/104.114 ms, and capacity waits zero in both.

Both monitor pairs had zero 10 ms digital gaps in the captured active/steady
windows. Active capture spans were 59,050/59,170 ms for combine and
59,090/59,130 ms for loopbacks, so startup/drain differences remain explicit.
RMS L/R medians by destination were combine A 1,273.51/1,270.51, combine B
1,276.83/1,275.97, loopback A 1,269.02/1,275.48, and loopback B
1,272.63/1,269.62; same-destination channel differences were below 0.6%.
All 11 markers were detected on both destinations and drift was 0 ms relative
to the first marker at 10 ms resolution. This is virtual stereo duplication
only, not acoustic synchronization or Bluetooth/radio evidence, and no
production winner is selected. Default, STOPPED state, null sinks, modules,
and temporary files were cleaned. An initial loopback preflight failed safely
due to missing `pulse.module.id` ownership parsing; no audio started, and the
corrected run verified module ownership with that property and source/sink
indices. The next candidate is an opt-in experimental backend only; the
production default must not change without further evidence.

## Verified repository state

- F01-005 is integrated in `dev` at `1dfa3a45105f4f79dfa7f6cd06d37117b0893605`
  and in `main` at `bbf58d4bbdfb836232375140ae0c1288c59665e5`.
- The MVP lists sinks, validates target selection, and manages one verified mono
  or L/R route per user session through the CLI.
- The application now contains pure domain/application contracts, a read-only
  PipeWire/PulseAudio discovery adapter, and fake-verifiable temporary mono/LR
  route lifecycles; it has no physical audibility or synchronization proof.
- It does not implement latency control, an AirPlay receiver, a REST/WebSocket
  API, or a web/PWA interface.
- CI runs Ruff and pytest on Python 3.11. Its development tools are installed
  from the pinned `requirements-dev.txt` file. PR #16 (feature→dev) and PR #17
  (dev→main) were verified with green push CI on the integrated trees at
  `1dfa3a4` and `bbf58d4`.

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

## DJ-F01-001 scope

The contract uses opaque output identities, human-readable names, and optional
metadata. A route requires exactly two distinct identities and supports `mono`
(the same source assigned to both outputs) and `lr` (left/right distribution).
Sample mixing and downmixing are intentionally outside this phase.

The application service resolves exact or unique substring queries, validates
the route, and delegates lifecycle operations to an injected audio adapter.
Fakes verify calls and failures without subprocesses, D-Bus, PipeWire, BlueZ, or
hardware. A route is not considered active because configuration was saved.

F00 local verification on the integrated baseline was 13 tests and Ruff passing.
F01-001 verification was 30 tests with Ruff passing; F01-002 verification is 49
full-suite tests with Ruff passing, recorded in the handoff.

## DJ-F01-002 scope

`PipeWireAudioAdapter` executes only the fixed user-session command
`pactl -f json list sinks` with a positive bounded timeout, injected runner, no
shell, and no routing side effects. It maps the runtime sink `name` to opaque
output identity, uses a safe local label when `description` is missing or
`(null)`, and retains only the allowlisted state, sample, driver, and selected
Bluetooth profile/codec metadata. It does not filter out HFP or local outputs.

Command failures, timeouts, unavailable executables, invalid JSON, malformed
sink structures, missing identities, and duplicate identities are typed
`AudioAdapterError` failures. A valid empty list is successful discovery.
Discovery remains read-only; route lifecycle commands are bounded, owned, and
covered by fakes only.

## DJ-F01-002 real read-only evidence

Dot executed `AudioEngineService(PipeWireAudioAdapter()).discover_outputs()`
in the authorized Debian user session in read-only mode. It discovered two
outputs with distinct identities: a safe local label (`Audio output 1`) at
`s32le 2ch 48000Hz` without a Bluetooth profile, and `WH-CH520` at
`s16le 2ch 48000Hz` with `device.api=bluez5` and
`api.bluez5.profile=a2dp-sink`. The G435 was not connected at that moment.

This evidence covers discovery only. No routing, playback, hardware activation,
or system configuration change occurred, and it does not establish dual-output
compatibility or synchronization.

## DJ-F01-003 scope (historical baseline)

At F01-003, `PipeWireAudioAdapter.start_route` supported `mono` only: it creates a
temporary `module-combine-sink` with the same stereo channel map on exactly two
validated runtime identities. It revalidates destinations, rejects unsafe or
non-A2DP Bluetooth identities, protects the user's default sink, verifies the
owned module and virtual sink, and returns an in-memory opaque handle.

`get_route_status` observes the owned module, virtual sink, and both
destinations. `stop_route` unloads only a module whose ownership and exact
arguments match the in-memory record, verifies cleanup, and supports idempotent
known stops. Cleanup refuses ambiguous generated sinks and uses bounded polling;
module listings accept the supported three- and four-column `pactl` forms. The
L/R route uses a stereo null sink and two fixed-target mono loopbacks with
explicit channel properties. Recovery derives the canonical three-module plan
and refuses altered or ambiguous resources. F02 latency/volume policy and
physical routing validation remain out of scope.

Hermetic tests cover the lifecycle and error paths. Dot also completed one
authorized live validation on Debian with PipeWire 1.4.2 and BlueZ 5.84 using
Logitech G435 and Sony WH-CH520, both A2DP. One low-amplitude synthetic 440 Hz
flow ran for 5 seconds through the temporary virtual sink; the virtual sink
and both Bluetooth sinks were RUNNING and `paplay` exited 0. `stop_route`
returned STOPPED, removed the module and virtual sink, and preserved the
original default sink.

This proves software routing from one source to two A2DP sinks and clean
lifecycle handling on the tested host. It does not prove audibility, acoustic
synchronization, latency compensation, or compatibility with the unavailable
JBL reference devices. No music or persistent system change was involved.

## DJ-F01-003 read-only discovery context

Dot observed ALSA, Sony WH-CH520 A2DP, and Logitech G435 A2DP outputs
simultaneously in the Debian session before this task. That observation was
read-only and did not create a route; it does not prove combined routing or
synchronization.

## DJ-F01-004 CLI route lifecycle

The CLI now uses `PipeWireAudioAdapter`, `AudioEngineService`, and a private
session manager for `list-sinks`, `start`, `status`, and `stop`. `mono` accepts
two exact-or-unique-substring display-name queries. `lr` uses the F01-005 graph
described below.

## DJ-F01-005 L/R split route

The CLI accepts `start --mode lr --a <left> --b <right>` and keeps the legacy
`--left/--right` pair. The adapter uses PipeWire 1.4.2's documented `channel_map`, explicit
`source`/`sink`, no-move, and `remix` options plus per-stream channel
properties. Hermetic tests cover exact arguments, fixed targets,
cross-process session state, rollback, partial cleanup, and default-sink
protection. No real route, playback, hardware, or system configuration was
used for this task. ACTIVE additionally requires exact loopback owner module
IDs and matching sink-input/source-output targets; it is still structural
observation, not proof of physical channel isolation or audibility. Dot
separately validated FL/FR separation and safe destination disappearance in an
isolated virtual-only session, not Bluetooth or physical devices.
The measured virtual run reported approximately A=999.39/2.50 and
B=1.25/999.40 for the two channel magnitudes, under the experimental 3%
leakage threshold. A second run removed destination A, observed FAILED, then
stopped cleanly without redirecting B or changing the private default.
The isolated CLI sequence also passed LR start, ACTIVE status, duplicate-start
rejection, clean stop, and final STOPPED status with no residual record or
modules.

Dot additionally validated the LR CLI with the two authorized A2DP substitutes
on Debian/PipeWire/BlueZ. A 12-second non-musical stereo stream with 440 Hz on
L and 880 Hz on R kept the virtual sink and both destinations RUNNING; both
loopbacks targeted their intended sinks and `paplay` exited 0. Stop removed
the record, virtual sink, and three modules while preserving the default sink.
This remains software/transport evidence only: physical audibility,
synchronization, and JBL compatibility are not established.

## DJ-F02-001 route volume

 F02-001 adds typed `VolumePercent` values from 0 through 100 and application/
session-manager operations for the active L/R route only. The adapter changes
the owned loopback's playback stream with `pactl set-sink-input-volume`, after
freshly verifying route ownership, loopback role, observed destination, unique
stream owner, and stream index; it reads back the result and rejects races or
inconsistent channel data. It never changes `set-sink-volume`, mute, defaults,
mono combine-sink routes, or unrelated streams.

CLI commands and persistent volume profiles are now implemented by F02-002;
mono volume behavior remains unsupported. The operation is bounded but `pactl` calls are not atomic with
PipeWire observation, so a concurrent stream replacement is detected by
revalidation/readback rather than made impossible.

Dot validated this contract in a private PipeWire 1.4.2/WirePlumber 0.5.8
virtual-only session with two stereo sinks. The CLI started an L/R route and
reported `ACTIVE`; fresh-process `RouteSessionManager` operations observed
100/100, then set A to 50 while B stayed 100, A to 0 while B stayed 100, and
finally A to 100 and B to 50. Digital magnitudes from synthetic 440 Hz/880 Hz
tones changed on the intended playback streams; 50% is the Pulse volume curve,
not a linear half-amplitude guarantee. Master volume, mute, and the default
were unchanged. Stop returned 0 and removed the virtual sink, owned modules,
and session record. This does not validate physical hardware, audibility,
latency, synchronization, or mono volume; CLI volume commands and profiles
remain outside this scope.

## DJ-F02-002 CLI and volume profiles

The CLI exposes `volume get/set --output a|b --percent 0..100`, delegating to
the active L/R playback-stream contract. Named profiles support explicit
`save`, `show`, and `apply` operations for only the A/B percentages. Names are
ASCII `[A-Za-z0-9_-]{1,48}`; overwrite requires `--replace`. Profiles contain
no device identities, MAC addresses, or ephemeral IDs and are stored as
0600 files in a 0700 `volume-profiles` directory under `XDG_CONFIG_HOME` or
`~/.config/dual-jbl-sound`. Legacy `config.json` is untouched. Pair application
holds the route lock, validates both values, and attempts to restore attempted
outputs if B fails; the two `pactl` changes are not atomic.

Dot validated the CLI in an isolated virtual-only PipeWire 1.4.2/WirePlumber
0.5.8 session with a temporary `XDG_CONFIG_HOME`. Independent processes
started an L/R route, read 100/100, set 70/25, saved and showed profile
`audit`, rejected duplicate save without changing the file, and explicitly
applied the profile after other values had been set. Profile directory, file,
and lock permissions were 0700/0600; a legacy `config.json` sentinel was
unchanged. Invalid names and missing profiles were rejected without creating
configuration state, and show worked without an active route.

PipeWire/WirePlumber restored the last stream values (15/90) when a new route
was started; this came from native policy restoration, not from the named
profile, which was not auto-applied. The explicit apply then restored 70/25.
This validates CLI/profile behavior only: no physical hardware, audibility,
latency, synchronization, or mono-volume behavior was tested.

## DJ-F02-003 fixed L/R delay

`DelayMilliseconds` is a typed integer from 0 through 1000. `start --mode lr`
accepts `--delay-a-ms` and `--delay-b-ms`; zero is omitted from the loopback
argv so the prior canonical plan remains unchanged. A non-zero value adds only
`latency_msec=N` to that role's `module-loopback`; mono rejects non-zero delay
before route creation. `delay get` reports requested values from the private
session record, not a measured offset. Delays persist with the exact L/R
resource plan so fresh status/stop/volume/profile processes preserve ownership;
records without delay fields remain compatible as 0/0.

The implementation relies on PipeWire/Pulse `module-loopback` creation latency.
It is a manual software delay request, not a guaranteed acoustic offset, live
adjustment, automatic calibration, or synchronization proof. Changing it
requires explicit stop/start. The implementation is integrated; virtual and
transport evidence is recorded, while acoustic acceptance remains open.

Dot later measured the virtual graph in an isolated PipeWire 1.4.2/WirePlumber
0.5.8 policy session using two stereo virtual outputs and a common-clock
digital capture. Five synthetic 80 ms pulses per condition produced baseline
delays of 0/0 ms, A=200/B=0 at +200 ms, and A=0/B=200 at -200 ms, with 5 ms
window resolution. This is digital virtual-graph evidence, not acoustic or
Bluetooth timing accuracy.

Cristian additionally authorized a Bluetooth transport check with Logitech G435
and Sony WH-CH520 in simultaneous A2DP. An L/R route with A=200/B=0 reported
ACTIVE and `delay get` 200/0; six low-level synthetic pulses ran through one
stereo stream with both sinks RUNNING and `paplay` successful. Stop cleaned all
resources and preserved master, mute, and default state. This confirms the
software path and requested-module placement only: no physical audibility,
acoustic offset, synchronization, or JBL compatibility was established.

## DJ-F02-004 physical validation handoff

Cristian postponed physical acceptance until a controlled acoustic environment
is available. Dot attempted one authorized microphone baseline with G435 and
WH-CH520 near the notebook microphone: both A2DP, route volumes 100, five
130 ms synthetic 600/1400 Hz pulses separated by 800 ms, and RAM-only capture.
Signal-to-noise and peak criteria did not detect all five frequency events
reliably, so no offset was inferred, no compensation was applied, and the
recording was discarded. Stop/status cleanup succeeded; master, mute, default,
microphone gain, and temporary recording state remained unchanged.

F02 is software-complete for L/R stream volume, explicit profiles, and fixed
requested delay, but physical audibility, acoustic offset, JBL reference
validation, synchronization, and mono volume remain open. F03 requires separate
authorization.

The session record lives under `$XDG_RUNTIME_DIR/dual-jbl-sound/`, requires a
user-owned 0700 directory and 0600 record/lock files, uses a non-blocking
`fcntl.flock` on a stable lock inode, and is atomically replaced. Record and
lock paths reject special files before opening, including FIFOs. It stores only schema/phase,
generated sink name, opaque handle, runtime destination identities, and the
ephemeral module ID. The legacy `ConfigStore` and HOME configuration are not
used as route activity evidence. There is no fallback to public `/tmp` and no
reboot persistence.

Fresh CLI processes revalidate exact module arguments, generated sink, module
ID when present, and destinations before reporting ACTIVE or unloading. A
missing module and virtual sink are observed as STOPPED; ambiguous or foreign
ownership remains FAILED and is not unloaded. Pending intent is cleared only
after an unequivocal STOPPED observation. The same-UID process boundary is
not a security boundary beyond filesystem ownership and locking.

F01-004 is integrated. Its mono CLI lifecycle is part of the current MVP.

### Authorized live CLI validation

Dot validated the user-facing lifecycle on Debian 13 with BlueZ 5.84 using
G435 and WH-CH520, both listed as A2DP, with no previous session. Independent
CLI processes completed mono start (exit 0), ACTIVE status, duplicate-start
rejection without session mutation, and one low-level non-musical 440 Hz tone
for 5 seconds through exactly one source stream to the application virtual
sink. The virtual sink and both destinations were RUNNING and `paplay` exited
0. Stop exited 0, status became STOPPED, the session record and application
module/sink were absent, and the original default sink remained unchanged.
The 0700 directory and 0600 record permissions were confirmed.

This proves the CLI software lifecycle on the tested host, not physical
audibility or acoustic synchronization. JBL reference-device compatibility
remains pending; private identifiers are omitted.

## DJ-F03-011 experimental mono topology — NO-GO

The experimental candidate from commits `01018c5` and `acd3e56` is retained only
on its feature branch and is not integrated into `dev` or `main`. It remains an
opt-in stereo null-sink plus two stereo-loopback graph; the production mono
`module-combine-sink` route is unchanged.

Independent audit found the candidate structurally sound in an isolated
PipeWire policy session: ACTIVE lifecycle, exact FL/FR endpoints, exact
`pulse.module.id` ownership, no-fallback/no-reconnect flags, digital 440/880 Hz
channel mapping to both destinations, clean STOPPED teardown, and unchanged
default sink. The candidate passed 307 tests, Ruff, formatting, diff checks, and
the 400-line limit on its branch.

Physical validation on Debian with PipeWire 1.4.2, WirePlumber 0.5.8, BlueZ
5.84, Logitech G435, and Sony WH-CH520 found the candidate unsuitable: during
the 60-second test the user heard only the Sony output. A direct G435 control
with the same type of synthetic signal was heard without interruption. A later
combine-sink control was heard on both devices. Digital RMS checks did not show
an inherent gain difference, but they did not establish acoustic continuity or
root cause. The candidate is therefore NO-GO for promotion; preserve it for
reference and continue with the original combine route.

### DJ-F03-012 latest physical diagnostic

The authorized 1000 ms / 128 KiB AirPlay run completed and cleaned up safely,
but intermittent cuts remained, perceived roughly every 7 and 3 seconds after
the first 7 seconds. It transferred 10,780,672 input and 10,649,600 output
bytes; the 131,072-byte residual queue matched the configured high-water bound.
Startup and post-start queue waits and empty episodes were zero. Producer
maximum wait was 0.1120 s; write maximum was 0.1612 s across 319 waits, with
10.0317 s accumulated. STOPPED/default cleanup passed, with no receiver,
listener, guard directory, or owned sink remaining. No cause, radio attribution,
synchronization, or improvement from 1000 ms is inferred.

Next diagnostic proposal: correlate read-only `pw-top`/graph error counters for
the exact owned stream with native Shairport 4.3.7 statistics using relative
timestamps, without storing PCM, raw logs, addresses, or credentials. This is
an observability plan, not a claim that the source of the cuts is known.

### AirPlay backend investigation

Shairport Sync 4.3.7 source and the extracted Debian binary were reviewed
without starting a receiver. The stdout backend has no timing/statistics
callback; the PulseAudio backend supports a named `pa.sink`, but uses no
`PA_STREAM_DONT_MOVE` flag and does not provide product-level ownership or
fail-closed fallback guarantees. The Debian build has no native PipeWire
backend. Upstream documents stdout/pipe as partial synchronization and
PulseAudio as less accurate than ALSA/sndio for timing.

A private PipeWire/PipeWire-Pulse probe with two null sinks and a `pacat`
client preserved explicit `target.object` and the requested no-fallback,
no-reconnect, and no-move node properties. Removing the owned sink did not
show an immediate move to the other sink. This was not a Shairport or physical
test and did not prove long-term loss handling, timing, cleanup, or acoustic
synchronization. PulseAudio is therefore an isolated experiment candidate,
not a production backend replacement.

### PulseAudio target-loss virtual probe with WirePlumber policy

A repeatable private probe used PipeWire 1.4.2, WirePlumber 0.5.8 `policy`,
private D-Bus/runtime/config/state, two null sinks, and an explicit `pacat`
target. The real graph showed two active stream links to the owned sink and
preserved `target.object` plus `node.dont-fallback`, `node.dont-reconnect`, and
`node.dont-move` properties. Removing the owned sink made the stream and links
disappear within one second; no link to the alternate sink was observed.

This validates an equivalent Pulse client in an isolated policy graph, not
Shairport's backend, long-term timing, or acoustic synchronization. The policy
selected `auto_null` during teardown, so default preservation was not accepted
as a product result. PulseAudio remains experimental and is not a production
replacement for stdout.

## DJ-F04-001 Bluetooth input feasibility

F04 is the active next phase by owner decision; AirPlay remains paused. This
entry records a feasibility plan only. On the current Debian host, the
read-only preconditions reported by Dot are BlueZ 5.84, PipeWire 1.4.2,
WirePlumber 0.5.8, a powered controller, Bluetooth Audio Source UUID 110a and
Audio Sink UUID 110b, pairable/discoverable disabled, and no current A2DP
outputs at the initial feasibility inspection. Later owner-authorized
observations are recorded below; this task does not change Bluetooth state.

The expected phone-to-host direction is the Debian A2DP sink role plus a
dynamic PipeWire source stream. PipeWire 1.4.2 normally exposes the remote
A2DP source as `Stream/Output/Audio` with
`api.bluez5.profile=a2dp-source`; it is not a phone `Audio/Sink` monitor.
HFP/HSP microphone capture is out of scope. The current product code only
discovers/owns output sinks and does not yet model ingress source ownership or
fail-closed teardown.

The proposed path is: owner-operated pairing without playback; read-only exact
BlueZ/PipeWire graph discovery; if the dynamic node appears only after playback,
use a low-volume, explicitly consented source test; verify its exact profile,
class, serial, ports, and links before any routing; then one-output ingress
validation, mono dual-output validation, optional L/R validation, and
target-loss/default/cleanup checks. A future
adapter must connect only the exact Bluetooth monitor to the owned route
virtual sink, verify source/target/link ownership, reject ambiguity and HFP,
and never move another stream or use the default sink. Phone-to-host plus two
host-to-headphone A2DP links is a three-link stress condition, not a
synchronization guarantee. No implementation or physical acceptance claim is
made yet.

### F04-001 source-model correction

The phone-input feasibility model is corrected: a remote A2DP source produces
a dynamic PipeWire Bluetooth media stream, not an `Audio/Sink` monitor. In
PipeWire 1.4.2 the default class is `Stream/Output/Audio`; `Audio/Source`
requires explicit `bluez5.media-source-role=input`. WirePlumber may auto-link
the source stream to the default sink, which is a fail-closed routing risk.

The future read-only preflight must inspect the exact BlueZ device/profile,
node class, serial, ports, and current links after pairing. If the node appears
only after playback, use a low-volume test only with explicit owner consent and
abort on wrong/default routing. No source-role policy change is part of F04-001.
Primary references are the PipeWire 1.4.2 BlueZ sources:
https://raw.githubusercontent.com/PipeWire/pipewire/1.4.2/spa/plugins/bluez5/bluez5-device.c
and
https://raw.githubusercontent.com/PipeWire/pipewire/1.4.2/spa/plugins/bluez5/media-source.c.

## DJ-F04-001 real Bluetooth source observation

Cristian paired the phone manually. A read-only observation found three
connected Bluetooth devices, two remote headphone sinks with `a2dp-sink`
profiles in SUSPENDED state, and a phone `audio-gateway` card. The phone's
active node was `Stream/Output/Audio` with `api.bluez5.profile=a2dp-source` and
SBC; two active links led to the internal ALSA sink. The owner confirmed phone
music was audible on Debian, and the dynamic source disappeared when playback
paused.

After explicit authorization, only the observed phone sink-input was moved to
the Sony sink for 30 seconds. It reached RUNNING, then the source stream
vanished on its own; playback was interrupted and ended. The connected devices
remained connected, default and volume were unchanged, and no active route or
stream remained. This is transport evidence only: it does not establish RF,
codec, WirePlumber, PipeWire, or triple-stream causality/compatibility.

Next control proposal: power off the second headphone and measure only the
phone-to-host-to-one-headphone path. Correlate read-only BlueZ card/transport
state, PipeWire node/link/xrun counters, codec state, and WirePlumber target or
stream-restore metadata with relative timestamps. Do not capture PCM, raw logs,
private IDs, or alter defaults/configuration.

### Owner-invoked dual-input harness

A temporary, unprivileged harness was prepared outside the repository at
`/tmp/djs-bt-dual.o66Y8Y/harness.py` (SHA-256
`9483b1332e0fef1fd4043e75223a6571c05cebba21c21015038b0c61f1377a36`). It is
not production code and has not been run. After the owner confirms the phone
and both A2DP headphones are connected, it requires exact display names,
records the default sink, rejects unrelated playback, starts the existing
mono combine route, and moves only the one observed phone sink-input to that
owned virtual sink. It checks the exact source node/profile/serial, target,
links, both selected sink states, and bounded cleanup. Restoration is attempted
only if the same source identity still targets the owned sink; route cleanup
uses `stop_owned` and verifies the default is unchanged. It does not pair,
discover, change profiles, alter volume/mute/default, or store audio/private
identifiers. The manual command is:

`/usr/bin/python3 -I -B /tmp/djs-bt-dual.o66Y8Y/harness.py --left "<exact output A>" --right "<exact output B>" --seconds 60`

No physical dual-input acceptance is claimed until that owner-invoked run is
completed and independently reviewed.

## F04-001 owner-authorized dual-input result

The original mono combine route was exercised manually for 60.3 seconds with
the phone A2DP source and both headphone sinks. The exact source identity and
serial stayed present, two source-to-owned-sink links were observed, both A2DP
outputs were RUNNING, and all three Bluetooth devices were connected. Cleanup
restored the source's original sink, stopped the route, preserved the default,
and removed owned resources. Both outputs were audible to the owner, but
intermittent cuts remained. This does not establish continuous playback,
acoustic synchronization, or a cause. BlueZ 5.84 remains unchanged by owner
decision.

### Buffering investigation boundary

PipeWire 1.4.2 `media-source.c` derives a decoder-buffer target from transport
timing and `clock.quantum-limit`; when decoded data is shorter than a graph
buffer, it pads the remainder with silence. The installed BlueZ SPA plugin
contains `clock.quantum-limit` and `bluez5.media-source-role`, but no
`bluez5.decode-buffer.latency` property was found in its strings. Do not use
newer-version properties without version evidence. Buffer tuning could reduce
jitter exposure, but cannot recover packets already lost and must not be
presented as a synchronization fix. No system or persistent tuning was made.

### Mobile-app feasibility

Official iOS documentation describes multi-route and A2DP output, but its
`dualRoute` mode is for input/output-capable secondary routes rather than a
general pair of A2DP outputs. Android documents simultaneous multi-device
routing as a privileged-app capability. The product therefore keeps the
Debian Bluetooth-ingress path as the practical F04 direction; mobile APIs do
not provide a universal unprivileged replacement.

## DJ-F04-002 explicit input architecture and diagnostics

The requested input choice is modeled as three mutually exclusive session
modes: local Debian playback, Bluetooth phone ingress, or experimental AirPlay.
There is no automatic switching, UI, or API selector in this unit. A selected
mode must not adopt another mode's stream; the existing dual engine remains the
single routing implementation. Bluetooth stability is viable at the transport
level but still has intermittent-cut evidence, while AirPlay remains
experimental.

A read-only, aggregate-only diagnostic is implemented at
`tools/bluetooth_stability_diagnostics.py`. It uses injected fixed-command
snapshots in tests and can later compare 90--120 second owner-run cases:
`local-dual`, `phone-internal`, `phone-sony`, and `phone-dual`. It measures
source presence and identity stability, source target/topology changes,
connected-device and RUNNING-sink ranges, exposed error-counter deltas, and
default-sink changes. It never changes routes, defaults, Bluetooth state, or
configuration and retains no audio or private identifiers. Zero observed error
counters are not proof of continuity because PipeWire's Bluetooth source can
pad short decoded buffers with silence.

### F04-002 diagnostic audit boundary

The collector's case labels are closed: `local-dual`, `phone-internal`,
`phone-sony`, and `phone-dual`. Each case requires explicit destination
selection and validates active links against the selected PipeWire destination
node IDs; two links to one destination do not count as dual coverage.
Connected-device and RUNNING-sink counts are context, not endpoint proof.
Direct exact source-to-one-sink topology can be verified for the single-output
cases; the collector does not claim the intermediate owned combine node for
dual cases, so those remain endpoint-coverage observations. Missing/ambiguous
sources, inactive or wrong-destination links, identity reuse, and incomplete
topology are reported as unverified.

`pw-top -b -n 1` ERR counters are correlated to the current `pw-dump` node ID
and `object.serial`. Only positive deltas across consecutive identical
identities are aggregated. Missing coverage, reset counters, or changed
identity yields `error_delta=null` and `error_coverage=false`; the diagnostic
never converts absent telemetry into zero.

## DJ-F04-003 Bluetooth stability findings

The owner-authorized physical comparison used the original production
`module-combine-sink` route and left BlueZ 5.84 unchanged. No recordings, raw
logs, MACs, song metadata, or private identifiers were retained.

- `phone-internal`: one iPhone A2DP source to ALSA with no headphone sinks
  connected; 90.528 seconds, 144 snapshots, stable identity/target/default,
  direct topology verified on every sample, one connected device, one RUNNING
  sink, ERR coverage true and delta 0. The owner reported no interruption.
- `phone-dual`: exact phone source, two active links to the owned combine sink,
  both A2DP sinks RUNNING, three connected devices; 90.16 seconds, 108 valid
  snapshots, ERR coverage true and delta 0, cleanup/restoration/default checks
  passed. The owner heard interference and near-cuts after both outputs became
  audible, with moments perceived as aligned.
- `local-dual`: the phone disconnected and a local stream used the same combine
  route; 90.65 seconds, 108 valid snapshots, ERR coverage true and delta 0,
  cleanup/restoration/default checks passed. The owner perceived both outputs
  with very little loss, much better than phone-dual.

The comparison suggests a difference in the phone-plus-two-Bluetooth-output
load, but does not establish RF, hardware, codec, BlueZ, PipeWire scheduling,
saturation, or another exclusive cause. It is not an acoustic synchronization
measurement, and zero ERR delta cannot exclude silence padding or missing
packets.

### F04-004 next step proposal

Keep the next investigation read-only or private-session-only: correlate exact
transport/source state, graph changes, `pw-top` counters, and decoder-buffer
telemetry available in PipeWire 1.4.2; compare local and phone paths using the
same aggregate protocol; and validate any quantum/buffering hypothesis in an
isolated virtual session before another physical trial. Do not change BlueZ,
Wi-Fi, codecs, system configuration, or increase buffers without evidence.

## DJ-F04-004 BlueZ transport diagnostics

Added a separate read-only `MediaTransport1` collector using BlueZ's official
D-Bus ObjectManager contract. It reads `Device`, A2DP `UUID`, `Codec`, `State`,
and optional `Delay`; configuration bytes, object paths, addresses, and raw
D-Bus output are not returned. It never acquires/releases transports or changes
Bluetooth state. BlueZ 5.84 was queried read-only and exposed the expected
transport property shape (`Device`, `UUID`, `Codec`, `Configuration`, `State`,
`Delay`, `Volume`).

The diagnostic reports aggregate role/state counts, transitions, identity
replacement, delay coverage/range, and ObjectManager coverage for the same
four bounded case labels. Delay is the documented one-tenth-millisecond BlueZ
unit, not acoustic latency. No F04-004 physical control was repeated; the
query validates interface shape only. Missing properties remain unknown.

### F04-004 selection hardening

Selectors are explicit exact `org.bluez.Device1` Alias/Name values per role
(`phone`, `output-a`, and `output-b` as required by the selected case). UUIDs
provide profile context only; they do not imply local/remote direction. A
missing or ambiguous expected role is not converted into zero or success. The
collector uses bounded ObjectManager calls and the system interpreter
(`/usr/bin/python3 -I -B`) because `dbus-python` is a system dependency.
State, codec, delay, and identity changes are reported separately, with delay
coverage/ranges per role. Coverage is false if an expected role or its delay is
missing in any sample.

## DJ-F04-005 Bluetooth transport findings

Dot's previously authorized physical observations on 2/1/2027 ART are
recorded in `docs/HANDOFF.md`; no new trial was run for this documentation
unit. The local-dual/phone-idle control ran 90.4937 s with 115 valid samples,
ERR delta 0, one state change, and no codec/delay/identity changes. The phone
active comparison ran 11.9247 s with 15 valid samples, ERR delta 0, one state
and one delay change, and no codec/identity changes before the phone
MediaTransport1 disappeared. Cleanup and default preservation succeeded.
These observations do not prove RF, packet loss, synchronization, or hardware
fault. F04-006 should design explicit loss detection and manual recovery with
non-reusable transport identity; it must not auto-reconnect or adopt another
source.

## DJ-F04-006 Bluetooth input session

Implemented the pure internal contract at
`src/dual_jbl_sound/bluetooth_input.py`. The state machine is
`waiting`/`active`/`lost`/`stopped`, uses a new generation and nonce for every
manual selection, correlates exact in-memory transport and PipeWire stream
identity, and invokes only an injected owned-route cleanup callback on loss.
It accepts both A2DP UUID contexts but requires an explicit PipeWire
`Stream/Output/Audio` `a2dp-source` observation. It ignores stale callbacks,
rejects source identity reuse, and never reconnects, adopts a replacement
stream, moves a foreign stream, or changes system state. Adapter/session
integration and virtual verification remain F04-007; no physical validation
was performed.

### F04-006 audit correction

The pure contract requires the resolver-confirmed opaque Device1 path in
addition to the display selector. A session cannot begin without confirmed
route ownership; cleanup remains unconfirmed while the owned route is pending
or active. Recovery requires a different nonce and `stop(selection)` rejects
stale selections. Sensitive in-memory fields are excluded from `repr` and
there is no persistence of transport, node, target, or route tokens.

## DJ-F04-007 Bluetooth input adapter

Implemented a read-only injected adapter and coordinator that transform exact
BlueZ transport and PipeWire graph fixtures into the F04-006 observation.
Activation requires one selected A2DP transport, exact Device1 path, source
class/profile, node/object identity, owned target/token, route validation, and
exactly two stereo links. Absence, ambiguity, malformed data, stale identity,
foreign target, or extra links fail closed without mutation. No real host
reader, Bluetooth action, or route move is used; F04-008 supplies the private
graph verification documented below.

For the future real reader, join `node.device.id` to the unique PipeWire
Device and compare `api.bluez5.path` with the selected Device1 path. Do not
compare a transport pointer with a D-Bus path; do not infer source direction
from UUID alone.

### F04-007 raw snapshot parser

The adapter now includes a pure raw parser for ObjectManager-shaped BlueZ and
pw-dump-shaped PipeWire data. It verifies connected Device1, one local UUID
110b transport, `node.device.id` to unique bluez Device/path join, source
class/profile, typed node/object IDs, trusted sink name/id/serial, distinct
FL/FR ports, and exactly two active links. Raw fixtures and coordinator tests
pass; the later F04-008 private harness validates the graph boundary, while
real Bluetooth/WirePlumber autorouting remains unverified.

### F04-007 raw-shape correction

The raw parser follows observed JSON keys: node `device.id`, Device
`object.serial`, Port `info.direction` (with the version-backed property
fallback), and Link `info.state` plus explicit input/output port and node IDs.
It accepts normalized dbus-python Boolean values for Device1 Connected. The
parser does not claim timestamp freshness. Private PipeWire/WirePlumber
integration was not run; tests are synthetic schema surrogates only.

### F04-007 Port direction correction

The parser normalizes observed private PipeWire `Port.info.direction`
`input`/`output` values to internal `in`/`out`, while checking the fallback
property for consistency. A private schema probe used only dummy/null sinks
and synthetic playback; it did not exercise BlueZ, WirePlumber policy, or
source-port negotiation. No real two-link integration is claimed.

## DJ-F04-008 private integration boundary

Added a 360-test synthetic integration surrogate covering raw snapshot parsing,
coordinator loss, owned cleanup, and explicit recovery with a new transport
path/route token/generation/nonce. Separately, Dot observed PipeWire 1.4.2 and
WirePlumber 0.5.8 in isolated runtime/config directories with
hardware/Bluetooth/video disabled and invalid D-Bus buses: real negotiated
FL/FR ports, two active links to an owned null sink, alternate-sink survival
after owned-target destruction, and cleanup across 22 observations. That run
did not execute the repository parser/coordinator and used only fixture
Device1/MediaTransport1 identity. Bluetooth transport, physical audio,
autorouting with real Bluetooth, and sync remain unverified.

## DJ-F04-009 SBC congestion findings

Owner-authorized Dot diagnostics on BlueZ 5.84/PipeWire 1.4.2/WirePlumber
0.5.8 found a stable 180.2 s local-to-Sony control, subjective cuts in the
G435-only case, and subjective cuts every 2--3 s in a 180.3 s local-dual
combine run. Cleanup, source restoration, and default preservation passed.
A stable 5745 MHz (5 GHz) Wi-Fi link was present in all three comparisons;
the user also reported no cuts for G435 direct from the iPhone, with duration
not measured. Sony-only ran 180.2 s/319 samples (ERR delta 0), G435-only ran
180.5 s/319 samples (ERR delta 0), and local-dual ran 180.3 s/305 exact-route
samples (303 RUNNING and 304 active transport samples per output, ERR delta 0).
The cuts are subjective reports alongside these counters, not causal proof.
A separate 45.4 s dual run at temporary log level 4 recorded 36 exact
reduce-bitpool events and 48 increase events, with SBC parameters 24--53;
logging was restored to level 2. These events prove observed transport
backpressure, not a total packet-loss count or a proven RF/hardware cause.
Reduce logging is rate-limited around 500 ms, and debug overhead is possible.

The PipeWire 1.4.2 source shows the SBC sink discarding a packet when its
transport flush returns `-EAGAIN`:
<https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/bluez5/media-sink.c#L824-L846>.
No exact per-device bitpool/rate control was found. The `bluez5.default.rate`
and `bluez5.default.channels` settings are monitor defaults, so no unsupported
knob or Python-side AIMD algorithm was added.

`combine.latency-compensate` is a supported combine-stream delay-buffer option
for matching stream latencies, but it does not repair SBC drops. The current
route remains unchanged; a virtual comparison with unequal controlled delays
was deferred because equal null-sink clocks would not provide a meaningful
transport-latency test. F04-009 therefore records diagnosis and a safe next
experiment, not a fix or physical synchronization acceptance.
