import fcntl
import json
import os
import stat
from pathlib import Path

import pytest

from dual_jbl_sound.domain import VolumePercent
from dual_jbl_sound.volume_profiles import VolumeProfile, VolumeProfileError, VolumeProfileStore


def _profile(name: str = "party") -> VolumeProfile:
    """Build one deterministic test profile."""
    return VolumeProfile(name, VolumePercent(25), VolumePercent(75))


def test_profile_store_roundtrip_and_private_modes(tmp_path: Path):
    """Persist only the named A/B values in private files."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.save(_profile())

    assert store.load("party") == _profile()
    assert stat.S_IMODE(store.base_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE((store.base_dir / "party.json").stat().st_mode) == 0o600
    assert set(json.loads((store.base_dir / "party.json").read_text())) == {
        "schema_version",
        "name",
        "a",
        "b",
    }


def test_profile_store_refuses_overwrite_without_replace(tmp_path: Path):
    """Require explicit replacement for an existing profile."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.save(_profile())
    with pytest.raises(VolumeProfileError, match="already exists"):
        store.save(_profile(), replace=False)


@pytest.mark.parametrize("name", ["", "a/b", "..", "a.json", "x" * 49])
def test_profile_name_is_bounded(name: str, tmp_path: Path):
    """Reject traversal, extensions, and names outside the documented alphabet."""
    with pytest.raises(VolumeProfileError):
        VolumeProfile(name, VolumePercent(1), VolumePercent(2))
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    with pytest.raises(VolumeProfileError):
        store.load(name)


def test_profile_store_rejects_invalid_schema_and_symlink(tmp_path: Path):
    """Reject extra schema fields and symlink profile paths."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.save(_profile())
    path = store.base_dir / "broken.json"
    path.write_text(json.dumps({"schema_version": 1, "name": "broken", "a": 1}))
    os.chmod(path, 0o600)
    with pytest.raises(VolumeProfileError, match="schema"):
        store.load("broken")
    path.unlink()
    path.write_text(
        '{"schema_version":1,"schema_version":1,"name":"broken","a":1,"b":2}'
    )
    os.chmod(path, 0o600)
    with pytest.raises(VolumeProfileError, match="duplicate"):
        store.load("broken")
    path.unlink()
    path.symlink_to(store.base_dir / "party.json")
    with pytest.raises(VolumeProfileError, match="safe regular"):
        store.load("broken")


def test_profile_store_rejects_fifo_without_blocking(tmp_path: Path):
    """Reject a special file before attempting a blocking read."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.base_dir.mkdir(mode=0o700)
    os.mkfifo(store.base_dir / "pipe.json", 0o600)
    with pytest.raises(VolumeProfileError, match="safe regular"):
        store.load("pipe")


def test_profile_load_does_not_create_missing_directory(tmp_path: Path):
    """A missing show target must not create configuration state."""
    base = tmp_path / "not-created"
    with pytest.raises(VolumeProfileError, match="does not exist"):
        VolumeProfileStore(base).load("party")
    assert not base.exists()


def test_profile_filename_must_match_payload_name(tmp_path: Path):
    """Reject a valid profile whose filename and stored name disagree."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.save(_profile("party"))
    path = store.base_dir / "other.json"
    path.write_text('{"schema_version":1,"name":"party","a":1,"b":2}')
    os.chmod(path, 0o600)
    with pytest.raises(VolumeProfileError, match="filename"):
        store.load("other")


def test_profile_store_rejects_hardlinked_profile(tmp_path: Path):
    """Reject a profile target with more than one directory entry."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.save(_profile())
    os.link(store.base_dir / "party.json", store.base_dir / "linked.json")
    with pytest.raises(VolumeProfileError, match="regular file"):
        store.load("linked")


def test_profile_store_rejects_symlinked_parent(tmp_path: Path):
    """Do not create the profile directory beneath a symlinked parent."""
    real = tmp_path / "real"
    real.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(real, target_is_directory=True)
    with pytest.raises(VolumeProfileError, match="parent"):
        VolumeProfileStore(linked / "volume-profiles").save(_profile())


def test_profile_store_rejects_oversized_file(tmp_path: Path):
    """Reject profile payloads above the bounded read size."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.base_dir.mkdir(mode=0o700)
    path = store.base_dir / "large.json"
    path.write_text("{" + "x" * 5000 + "}")
    os.chmod(path, 0o600)
    with pytest.raises(VolumeProfileError, match="too large"):
        store.load("large")


def test_profile_store_lock_contention_is_safe(tmp_path: Path):
    """Reject a concurrent profile operation without writing a second inode."""
    store = VolumeProfileStore(tmp_path / "volume-profiles")
    store.save(_profile())
    lock_path = store.base_dir / ".lock"
    fd = os.open(lock_path, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(VolumeProfileError, match="in progress"):
            store.load("party")
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
