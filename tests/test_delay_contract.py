import pytest

from dual_jbl_sound.domain import (
    AudioOutput,
    DelayMilliseconds,
    InvalidRouteError,
    RouteMode,
    RouteRequest,
)


def _request(mode: RouteMode = RouteMode.LR, delays=(0, 0)) -> RouteRequest:
    """Build a route request with deterministic outputs and delays."""
    return RouteRequest(
        (AudioOutput("one", "One"), AudioOutput("two", "Two")), mode, delays
    )


@pytest.mark.parametrize("value", [True, False, -1, 1001, 1.5, "10"])
def test_delay_rejects_invalid_domain_values(value):
    """Keep delay configuration integer, non-negative, and bounded."""
    with pytest.raises(ValueError):
        DelayMilliseconds(value)


def test_delay_request_preserves_independent_values():
    """Keep the two requested output delays ordered and typed."""
    request = _request(delays=(200, 0))
    assert tuple(delay.value for delay in request.delays) == (200, 0)


def test_mono_rejects_nonzero_delay():
    """Reject delay options for mono before infrastructure use."""
    with pytest.raises(InvalidRouteError, match="delays"):
        _request(RouteMode.MONO, (1, 0))
