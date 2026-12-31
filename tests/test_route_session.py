"""Hermetic cross-process lifecycle tests using a shared pactl fake."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from dual_jbl_sound.domain import RouteMode
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeState
from dual_jbl_sound.route_session import RouteSessionError, RouteSessionManager, SessionStatus
from dual_jbl_sound.session_store import (
    RouteSessionRecord,
    SessionStore,
    SessionStoreError,
)


class SharedRunner:
    """Simulate one user PipeWire session shared by separate adapters."""

    def __init__(self) -> None:
        """Initialize sinks, modules, and command history."""
        self.sinks: list[dict[str, Any]] = [
            {
                "name": "one",
                "description": "One",
                "properties": {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"},
            },
            {
                "name": "two",
                "description": "Two",
                "properties": {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"},
            },
        ]
        self.modules: dict[int, tuple[str, str]] = {}
        self.calls: list[list[str]] = []
        self.default = "one"
        self.unload_returncode = 0
        self.invalid_load_id = False
        self.corrupt_load_args = False

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Execute supported read-only and owned lifecycle commands."""
        del kwargs
        self.calls.append(args)
        if args == ["pactl", "-f", "json", "list", "sinks"]:
            return self._result(args, json.dumps(self.sinks))
        if args == ["pactl", "get-default-sink"]:
            return self._result(args, f"{self.default}\n")
        if args == ["pactl", "list", "short", "modules"]:
            lines = []
            for module_id, value in self.modules.items():
                name, arguments = (
                    value if isinstance(value, tuple) else ("module-combine-sink", value)
                )
                lines.append(f"{module_id}\t{name}\t{arguments}")
            return self._result(args, "\n".join(lines))
        if args in (
            ["pactl", "-f", "json", "list", "sink-inputs"],
            ["pactl", "-f", "json", "list", "source-outputs"],
        ):
            kind = args[-1]
            rows = []
            for module_id, value in self.modules.items():
                name, arguments = (
                    value if isinstance(value, tuple) else ("module-combine-sink", value)
                )
                if name != "module-loopback":
                    continue
                values = dict(token.split("=", 1) for token in arguments.split() if "=" in token)
                key = "sink" if kind == "sink-inputs" else "source"
                rows.append({key: values[key], "properties": {"pulse.module.id": module_id}})
            return self._result(args, json.dumps(rows))
        if args[:2] == ["pactl", "load-module"]:
            arguments = " ".join(args[3:])
            module_name = args[2]
            if self.corrupt_load_args and module_name == "module-combine-sink":
                arguments = arguments.replace(
                    "channel_map=front-left,front-right", "channel_map=wrong"
                )
            module_id = 41 + len(self.modules)
            self.modules[module_id] = (module_name, arguments)
            sink_name = next(
                (item.split("=", 1)[1] for item in args[3:] if item.startswith("sink_name=")),
                None,
            )
            if sink_name is not None and module_name in {"module-combine-sink", "module-null-sink"}:
                self.sinks.append({"name": sink_name, "description": "Virtual", "properties": {}})
            return self._result(
                args, "not-a-number\n" if self.invalid_load_id else f"{module_id}\n"
            )
        if args[:2] == ["pactl", "unload-module"]:
            if self.unload_returncode:
                return subprocess.CompletedProcess(args, self.unload_returncode, "", "")
            value = self.modules.pop(int(args[2]), ("", ""))
            _, arguments = value if isinstance(value, tuple) else ("module-combine-sink", value)
            sink_name = next(
                (
                    item.split("=", 1)[1]
                    for item in arguments.split()
                    if item.startswith("sink_name=")
                ),
                None,
            )
            self.sinks[:] = [sink for sink in self.sinks if sink["name"] != sink_name]
            return self._result(args)
        raise AssertionError(f"Unexpected fake command: {args}")

    @staticmethod
    def _result(args: list[str], stdout: str = "") -> subprocess.CompletedProcess[str]:
        """Build a successful text process result."""
        return subprocess.CompletedProcess(args, 0, stdout, "")


def _manager(runner: SharedRunner, directory) -> RouteSessionManager:
    """Create a fresh adapter and session manager over shared fake state."""
    adapter = PipeWireAudioAdapter(runner=runner, sleeper=lambda _: None, poll_attempts=2)
    return RouteSessionManager(adapter, SessionStore(directory))


def test_start_status_stop_across_three_process_instances(tmp_path):
    """Persist ownership so fresh status and stop processes can recover it."""
    runner = SharedRunner()

    first = _manager(runner, tmp_path)
    result = first.start(RouteMode.MONO, "One", "Two")
    second = _manager(runner, tmp_path)
    third = _manager(runner, tmp_path)

    assert result.handle.value.startswith("dual_jbl_sound_route_")
    assert result.sink_name.startswith("dual_jbl_sound_")
    assert second.status() is SessionStatus.ACTIVE
    assert third.stop() is SessionStatus.STOPPED
    assert third.stop() is SessionStatus.STOPPED
    assert not runner.modules


def test_stop_owned_refuses_replaced_session(tmp_path):
    """Never stop a replacement route through an old foreground ownership token."""
    runner = SharedRunner()
    manager = _manager(runner, tmp_path)
    result = manager.start(RouteMode.MONO, "One", "Two")
    expected = manager.bridge_target()
    store = SessionStore(tmp_path)
    store.save(
        RouteSessionRecord(
            phase="active",
            sink_name="dual_jbl_sound_replacement",
            handle="dual_jbl_sound_route_0123456789abcdef",
            destinations=("one", "two"),
            module_id=999,
        )
    )

    with pytest.raises(RouteSessionError, match="ownership changed"):
        manager.stop_owned(expected)

    assert result.handle.value in expected.route_handle
    assert 41 in runner.modules


def test_start_rejects_second_route_without_mutating_adapter(tmp_path):
    """Prevent a second session from creating another virtual route."""
    runner = SharedRunner()
    manager = _manager(runner, tmp_path)
    manager.start(RouteMode.MONO, "One", "Two")
    load_count = len(
        [call for call in runner.calls if call[1:3] == ["load-module", "module-combine-sink"]]
    )

    with pytest.raises(RouteSessionError, match="already exists"):
        _manager(runner, tmp_path).start(RouteMode.MONO, "One", "Two")

    assert (
        len([call for call in runner.calls if call[1:3] == ["load-module", "module-combine-sink"]])
        == load_count
    )


def test_lr_session_lifecycle_and_invalid_selection(tmp_path):
    """Persist an L/R route and still reject missing targets before loading."""
    runner = SharedRunner()
    manager = _manager(runner, tmp_path)

    manager.start(RouteMode.LR, "One", "Two")
    assert manager.status() is SessionStatus.ACTIVE
    assert manager.stop() is SessionStatus.STOPPED
    with pytest.raises(RouteSessionError):
        manager.start(RouteMode.MONO, "missing", "Two")

    assert SessionStore(tmp_path).load() is None
    assert not runner.modules


def test_pending_record_with_exact_active_route_is_recoverable(tmp_path):
    """Resolve a pending record by one exact module match and stop it safely."""
    runner = SharedRunner()
    first = _manager(runner, tmp_path)
    result = first.start(RouteMode.MONO, "One", "Two")
    runtime = first._adapter.export_route_state(result.handle)
    SessionStore(tmp_path).save(
        RouteSessionRecord(
            phase="pending",
            sink_name=runtime.sink_name,
            handle="pending_0123456789abcdef",
            destinations=runtime.destinations,
        )
    )

    recovered = _manager(runner, tmp_path)

    assert recovered.status() is SessionStatus.PENDING
    assert recovered.stop() is SessionStatus.STOPPED
    assert not runner.modules


def test_missing_resources_are_stopped_but_stale_record_is_left_for_stop(tmp_path):
    """Treat demonstrably absent resources as stopped without trusting the file alone."""
    runner = SharedRunner()
    store = SessionStore(tmp_path)
    store.save(
        RouteSessionRecord(
            phase="active",
            sink_name="dual_jbl_sound_old",
            handle="dual_jbl_sound_route_0123456789abcdef",
            destinations=("one", "two"),
            module_id=41,
        )
    )
    manager = _manager(runner, tmp_path)

    assert manager.status() is SessionStatus.STOPPED
    assert store.load() is not None
    assert manager.stop() is SessionStatus.STOPPED
    assert store.load() is None


def test_recycled_module_id_fails_and_stop_preserves_record(tmp_path):
    """Never unload a module whose exact ID no longer matches the record."""
    runner = SharedRunner()
    manager = _manager(runner, tmp_path)
    manager.start(RouteMode.MONO, "One", "Two")
    record = SessionStore(tmp_path).load()
    assert record is not None
    runner.modules = {
        99: " ".join(
            [
                f"sink_name={record.sink_name}",
                "sinks=one,two",
                "channels=2",
                "channel_map=front-left,front-right",
            ]
        )
    }

    fresh = _manager(runner, tmp_path)
    assert fresh.status() is SessionStatus.FAILED
    with pytest.raises(RouteSessionError):
        fresh.stop()
    assert SessionStore(tmp_path).load() is not None
    assert not any(call[:2] == ["pactl", "unload-module"] for call in runner.calls)


def test_conflicting_named_module_without_sink_is_failed(tmp_path):
    """Do not call a missing-resource state STOPPED when a named conflict exists."""
    runner = SharedRunner()
    store = SessionStore(tmp_path)
    store.save(
        RouteSessionRecord(
            phase="active",
            sink_name="dual_jbl_sound_conflict",
            handle="dual_jbl_sound_route_0123456789abcdef",
            destinations=("one", "two"),
            module_id=41,
        )
    )
    runner.modules[99] = "sink_name=dual_jbl_sound_conflict sinks=other,other channels=2"

    assert _manager(runner, tmp_path).status() is SessionStatus.FAILED
    assert not any(call[:2] == ["pactl", "unload-module"] for call in runner.calls)


def test_exact_module_without_sink_can_be_stopped_safely(tmp_path):
    """Restore exact ownership for cleanup even when the virtual sink disappeared."""
    runner = SharedRunner()
    sink_name = "dual_jbl_sound_partial"
    runner.modules[41] = (
        f"sink_name={sink_name} sinks=one,two channels=2 channel_map=front-left,front-right"
    )
    SessionStore(tmp_path).save(
        RouteSessionRecord(
            phase="active",
            sink_name=sink_name,
            handle="dual_jbl_sound_route_0123456789abcdef",
            destinations=("one", "two"),
            module_id=41,
        )
    )

    assert _manager(runner, tmp_path).stop() is SessionStatus.STOPPED
    assert not runner.modules
    assert SessionStore(tmp_path).load() is None


def test_adapter_rejects_forged_runtime_state_before_commands(tmp_path):
    """Keep adapter restore validation independent from the JSON store."""
    runner = SharedRunner()
    adapter = PipeWireAudioAdapter(runner=runner, sleeper=lambda _: None)
    state = RouteRuntimeState(
        handle="arbitrary",
        sink_name="dual_jbl_sound_bad",
        destinations=("one", "two"),
        module_id=True,
    )

    with pytest.raises(AudioAdapterError, match="invalid"):
        adapter.restore_route_state(state)

    assert runner.calls == []


def test_start_failure_with_confirmed_cleanup_removes_pending_state(tmp_path):
    """Clear intent after the adapter proves a failed load left no resources."""
    runner = SharedRunner()
    runner.invalid_load_id = True

    with pytest.raises(RouteSessionError):
        _manager(runner, tmp_path).start(RouteMode.MONO, "One", "Two")

    assert SessionStore(tmp_path).load() is None
    assert not runner.modules


def test_start_failure_with_partial_uncertain_state_preserves_pending(tmp_path):
    """Keep pending evidence when exact cleanup ownership cannot be proven."""
    runner = SharedRunner()
    runner.invalid_load_id = True
    runner.corrupt_load_args = True

    with pytest.raises(RouteSessionError):
        _manager(runner, tmp_path).start(RouteMode.MONO, "One", "Two")

    record = SessionStore(tmp_path).load()
    assert record is not None
    assert record.phase == "pending"
    assert runner.modules
    assert not any(call[:2] == ["pactl", "unload-module"] for call in runner.calls)


def test_corrupt_record_is_rejected_before_audio_commands(tmp_path):
    """Reject malformed schema state without calling the adapter."""
    store = SessionStore(tmp_path)
    store.base_dir.mkdir(mode=0o700, exist_ok=True)
    store.record_path.write_text('{"phase":"active"}', encoding="utf-8")
    runner = SharedRunner()

    with pytest.raises(SessionStoreError):
        _manager(runner, tmp_path).status()

    assert runner.calls == []


class ActiveSaveFailureStore(SessionStore):
    """Fail only when active state is persisted after route creation."""

    def save(self, record: RouteSessionRecord) -> None:
        """Raise for active state while allowing pending intent state."""
        if record.phase == "active":
            raise SessionStoreError("simulated active save failure")
        super().save(record)


def test_active_persist_failure_cleans_route_and_record(tmp_path):
    """Stop a newly created route when active persistence fails."""
    runner = SharedRunner()
    adapter = PipeWireAudioAdapter(runner=runner, sleeper=lambda _: None, poll_attempts=2)
    manager = RouteSessionManager(adapter, ActiveSaveFailureStore(tmp_path))

    with pytest.raises(RouteSessionError):
        manager.start(RouteMode.MONO, "One", "Two")

    assert not runner.modules
    assert ActiveSaveFailureStore(tmp_path).load() is None


def test_stop_failure_preserves_record_for_retry(tmp_path):
    """Keep ownership state when the adapter cannot confirm unload."""
    runner = SharedRunner()
    _manager(runner, tmp_path).start(RouteMode.MONO, "One", "Two")
    runner.unload_returncode = 1

    with pytest.raises(RouteSessionError):
        _manager(runner, tmp_path).stop()

    assert SessionStore(tmp_path).load() is not None
    assert runner.modules
