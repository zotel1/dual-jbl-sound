"""Tests for the read-only AirPlay capability probe."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

import pytest

from dual_jbl_sound.airplay import AirPlayCapabilityProbe


@dataclass
class FakeRunner:
    """Return deterministic version and help responses."""

    version: str = "Shairport Sync version 4.3.7"
    help_text: str = "output_backends: pa alsa; mdns_backends: avahi"
    calls: list[list[str]] | None = None

    def __post_init__(self) -> None:
        """Initialize the command call ledger."""
        self.calls = []

    def __call__(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Return the response for a fixed probe argument."""
        del kwargs
        assert self.calls is not None
        self.calls.append(args)
        output = self.version if args[-1] == "--version" else self.help_text
        return subprocess.CompletedProcess(args, 0, output, "")


def test_probe_reports_available_backends_without_starting_receiver():
    """Report version and exact backend hints using only read-only arguments."""
    runner = FakeRunner()
    probe = AirPlayCapabilityProbe(
        runner=runner, executable_locator=lambda _: "/usr/bin/shairport-sync"
    )

    result = probe.probe()

    assert result.available is True
    assert result.version == "4.3.7"
    assert result.pulse_backend is True
    assert result.stdout_backend is False
    assert result.avahi_backend is True
    assert runner.calls == [
        ["/usr/bin/shairport-sync", "--version"],
        ["/usr/bin/shairport-sync", "--help"],
    ]


def test_probe_returns_unavailable_without_running_when_executable_is_absent():
    """Treat an absent package as a safe capability result with no subprocess."""
    runner = FakeRunner()
    probe = AirPlayCapabilityProbe(runner=runner, executable_locator=lambda _: None)

    result = probe.probe()

    assert result.available is False
    assert result.reason == "receiver executable is not installed"
    assert runner.calls == []


@pytest.mark.parametrize("failure", [FileNotFoundError(), PermissionError(), OSError()])
def test_probe_maps_runner_failures_to_unavailable(failure: Exception):
    """Avoid leaking process details when a read-only probe cannot run."""
    def runner(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Raise one deterministic process failure."""
        del args, kwargs
        raise failure

    probe = AirPlayCapabilityProbe(runner=runner, executable_locator=lambda _: "/bin/receiver")

    result = probe.probe()

    assert result.available is False
    assert result.reason == "version probe failed"


def test_probe_rejects_nonzero_or_unparseable_version():
    """Do not advertise a receiver when version output is not trustworthy."""
    def runner(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Return malformed version output for the first probe."""
        del kwargs
        return subprocess.CompletedProcess(args, 1, "not a version", "private stderr")

    probe = AirPlayCapabilityProbe(runner=runner, executable_locator=lambda _: "/bin/receiver")

    result = probe.probe()

    assert result.available is False
    assert result.version is None
    assert "private stderr" not in str(result)


def test_probe_requires_clean_help_and_uses_standalone_backend_tokens():
    """Avoid treating option names or embedded text as backend capabilities."""
    runner = FakeRunner(help_text="--pa-option; backend=avahiX")
    probe = AirPlayCapabilityProbe(runner=runner, executable_locator=lambda _: "/bin/receiver")

    result = probe.probe()

    assert result.available is True
    assert result.pulse_backend is False
    assert result.avahi_backend is False


def test_probe_reports_stdout_backend_without_inferencing_airplay_generation():
    """Expose stdout support while leaving protocol generation unspecified."""
    runner = FakeRunner(help_text="output_backends: stdout pa; mdns_backends: avahi")
    probe = AirPlayCapabilityProbe(runner=runner, executable_locator=lambda _: "/bin/receiver")

    result = probe.probe()

    assert result.available is True
    assert result.stdout_backend is True


@pytest.mark.parametrize("timeout", [0, -1, 10.1])
def test_probe_rejects_unbounded_timeout(timeout: float):
    """Keep capability checks finite and bounded."""
    with pytest.raises(ValueError, match="timeout_seconds"):
        AirPlayCapabilityProbe(timeout_seconds=timeout)
