from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypeVar

Target = TypeVar("Target")


class TargetSelectionError(Exception):
    """Indicate that a target query cannot resolve to one output."""


def _name(candidate: object) -> str:
    """Read the display name shared by legacy sinks and domain outputs."""
    value = getattr(candidate, "name", None)
    if not isinstance(value, str):
        raise TargetSelectionError("Target has no valid display name.")
    return value


def _identity(candidate: object) -> Any:
    """Read an opaque identity or fall back to the legacy sink id."""
    identity = getattr(candidate, "identity", None)
    if identity is not None:
        return identity
    legacy_id = getattr(candidate, "id", None)
    if legacy_id is not None:
        return legacy_id
    raise TargetSelectionError("Target has no valid identity.")


def _match_one(targets: Sequence[Target], query: str) -> Target:
    """Resolve one exact or unique substring target query."""
    if not query or not query.strip():
        raise TargetSelectionError("Target query must not be empty.")

    exact_matches = [target for target in targets if _name(target) == query]
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1:
        names = ", ".join(_name(match) for match in exact_matches)
        raise TargetSelectionError(f"Query '{query}' is ambiguous. Matches: {names}")

    matches = [target for target in targets if query in _name(target)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(_name(match) for match in matches)
        raise TargetSelectionError(f"Query '{query}' is ambiguous. Matches: {names}")

    raise TargetSelectionError(f"Query '{query}' did not match any sink.")


def select_targets(
    targets: Sequence[Target],
    left_query: str,
    right_query: str,
) -> tuple[Target, Target]:
    """Resolve two target queries and reject duplicate identities."""
    left = _match_one(targets, left_query)
    right = _match_one(targets, right_query)

    if _identity(left) == _identity(right):
        raise TargetSelectionError("Left and right targets must be different sinks.")

    return left, right
