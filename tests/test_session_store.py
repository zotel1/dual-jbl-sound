import json
import os
from pathlib import Path

import pytest

from dual_jbl_sound.session_store import (
    RouteSessionRecord,
    SessionLockBusy,
    SessionStore,
    SessionStoreError,
)


def _record(phase: str = "active") -> RouteSessionRecord:
    """Build a valid private route record for store tests."""
    return RouteSessionRecord(
        phase=phase,
        sink_name="dual_jbl_sound_test",
        handle="dual_jbl_sound_route_test",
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


def test_store_requires_xdg_runtime_without_fallback(monkeypatch, tmp_path: Path):
    """Reject the default store when the private runtime directory is absent."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)

    with pytest.raises(SessionStoreError, match="XDG_RUNTIME_DIR"):
        SessionStore()

    assert not (tmp_path / "dual-jbl-sound").exists()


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


def test_store_rejects_permissive_directory_and_record_modes(tmp_path: Path):
    """Require user-only permissions on directory and record."""
    store = SessionStore(tmp_path / "runtime")
    store.save(_record())
    os.chmod(store.base_dir, 0o755)

    with pytest.raises(SessionStoreError, match="0700"):
        store.load()


def test_lock_is_non_blocking_and_not_persisted_as_active_state(tmp_path: Path):
    """Reject a concurrent operation without leaving a lock marker afterward."""
    first = SessionStore(tmp_path / "runtime")
    second = SessionStore(tmp_path / "runtime")

    with first.locked():
        with pytest.raises(SessionLockBusy):
            with second.locked():
                pass
        assert (first.base_dir / ".lock").exists()

    assert not (first.base_dir / ".lock").exists()
