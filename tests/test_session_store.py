import json
import os
from pathlib import Path

import pytest

from dual_jbl_sound.session_store import (
    RouteSessionRecord,
    SessionLockBusy,
    SessionResource,
    SessionStore,
    SessionStoreError,
)


def _record(phase: str = "active") -> RouteSessionRecord:
    """Build a valid private route record for store tests."""
    return RouteSessionRecord(
        phase=phase,
        sink_name="dual_jbl_sound_test",
        handle=(
            "pending_0123456789abcdef"
            if phase == "pending"
            else "dual_jbl_sound_route_0123456789abcdef"
        ),
        destinations=("one", "two"),
        module_id=41 if phase == "active" else None,
    )


def test_store_roundtrip_is_atomic_and_private(tmp_path: Path):
    """Persist and reload only the validated minimal route state."""
    store = SessionStore(tmp_path / "runtime")

    store.save(_record())

    assert store.load() == _record()
    assert store.base_dir.stat().st_mode & 0o777 == 0o700
    assert store.record_path.stat().st_mode & 0o777 == 0o600


def test_store_restores_legacy_record_without_delay_fields(tmp_path: Path):
    """Treat absent delay fields as zero without discarding an active record."""
    store = SessionStore(tmp_path / "runtime")
    store._ensure_directory()
    payload = _record().to_dict()
    payload.pop("delays")
    store.record_path.write_text(json.dumps(payload))
    store.record_path.chmod(0o600)

    record = store.load()
    assert record is not None
    assert tuple(delay.value for delay in record.delays) == (0, 0)


def test_store_rejects_mixed_mono_and_lr_state():
    """Reject resources on mono records and a module ID on L/R records."""
    resource = SessionResource(41, "module-loopback", "source=one sink=two")
    with pytest.raises(SessionStoreError, match="Mono route"):
        RouteSessionRecord(
            phase="active",
            sink_name="dual_jbl_sound_test",
            handle="dual_jbl_sound_route_0123456789abcdef",
            destinations=("one", "two"),
            module_id=41,
            resources=(resource,),
        )
    with pytest.raises(SessionStoreError, match="L/R route"):
        RouteSessionRecord(
            phase="active",
            sink_name="dual_jbl_sound_lr_test",
            handle="dual_jbl_sound_route_0123456789abcdef",
            destinations=("one", "two"),
            module_id=41,
            mode="lr",
        )


def test_store_requires_xdg_runtime_without_fallback(monkeypatch, tmp_path: Path):
    """Reject the default store when the private runtime directory is absent."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)

    with pytest.raises(SessionStoreError, match="XDG_RUNTIME_DIR"):
        SessionStore()

    assert not (tmp_path / "dual-jbl-sound").exists()


def test_store_rejects_relative_symlinked_or_permissive_runtime_root(
    monkeypatch, tmp_path: Path
):
    """Require an existing absolute, real, user-only XDG runtime directory."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", "relative")
    with pytest.raises(SessionStoreError, match="absolute"):
        SessionStore()

    root = tmp_path / "runtime-root"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(root))
    assert SessionStore().base_dir == root / "dual-jbl-sound"

    root.chmod(0o755)
    with pytest.raises(SessionStoreError, match="0700"):
        SessionStore()

    root.chmod(0o700)
    link = tmp_path / "runtime-link"
    link.symlink_to(root, target_is_directory=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(link))
    with pytest.raises(SessionStoreError, match="directory"):
        SessionStore()


def test_store_rejects_corrupt_json_and_symlinks(tmp_path: Path):
    """Never follow or silently replace an unsafe route record."""
    store = SessionStore(tmp_path / "runtime")
    store.save(_record())
    store.record_path.write_text("{bad", encoding="utf-8")

    with pytest.raises(SessionStoreError, match="corrupt"):
        store.load()

    store.record_path.unlink()
    target = tmp_path / "target.json"
    target.write_text(json.dumps(_record().to_dict()), encoding="utf-8")
    store.record_path.symlink_to(target)

    with pytest.raises(SessionStoreError, match="regular file"):
        store.load()

    store.record_path.unlink()
    store.record_path.symlink_to(tmp_path / "missing.json")
    with pytest.raises(SessionStoreError, match="safe regular file"):
        store.load()


def test_store_rejects_fifo_record_without_blocking(tmp_path: Path):
    """Reject a special record path without waiting for a FIFO writer."""
    store = SessionStore(tmp_path / "runtime")
    store.base_dir.mkdir(mode=0o700)
    os.mkfifo(store.record_path, 0o600)

    with pytest.raises(SessionStoreError, match="safe regular file"):
        store.load()


def test_store_rejects_special_lock_path(tmp_path: Path):
    """Reject a special lock object before opening or locking it."""
    store = SessionStore(tmp_path / "runtime")
    store.base_dir.mkdir(mode=0o700)
    os.mkfifo(store.base_dir / ".lock", 0o600)

    with pytest.raises(SessionStoreError, match="regular file"):
        with store.locked():
            pass


def test_store_rejects_permissive_directory_and_record_modes(tmp_path: Path):
    """Require user-only permissions on directory and record."""
    store = SessionStore(tmp_path / "runtime")
    store.save(_record())
    os.chmod(store.base_dir, 0o755)

    with pytest.raises(SessionStoreError, match="0700"):
        store.load()


@pytest.mark.parametrize(
    "changes",
    [
        {"phase": "active", "module_id": None},
        {"phase": "pending", "module_id": 41},
        {"destinations": ["one", "one"]},
        {"destinations": ["unsafe:name", "two"]},
        {"sink_name": "dual_jbl_sound_"},
        {"handle": "arbitrary"},
        {"module_id": True},
    ],
)
def test_record_rejects_incoherent_or_unsafe_schema(changes):
    """Reject forged phase, ownership, identity, and numeric fields."""
    data = _record().to_dict()
    data.update(changes)

    with pytest.raises(SessionStoreError):
        RouteSessionRecord.from_dict(data)


def test_lock_inode_is_stable_and_non_blocking(tmp_path: Path):
    """Reject contention while retaining one stable lock inode across releases."""
    first = SessionStore(tmp_path / "runtime")
    second = SessionStore(tmp_path / "runtime")

    with first.locked():
        with pytest.raises(SessionLockBusy):
            with second.locked():
                pass
        assert (first.base_dir / ".lock").exists()
        inode = (first.base_dir / ".lock").stat().st_ino

    with second.locked():
        assert (second.base_dir / ".lock").stat().st_ino == inode

    (first.base_dir / ".lock").chmod(0o644)
    with pytest.raises(SessionStoreError, match="0600"):
        with first.locked():
            pass
