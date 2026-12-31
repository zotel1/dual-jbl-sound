"""Pure validation helpers for private route session records."""

from __future__ import annotations

import re
from typing import Any


def safe_generated_name(value: Any) -> bool:
    """Validate the bounded adapter-owned sink namespace."""
    return (
        isinstance(value, str)
        and len(value) <= 128
        and re.fullmatch(r"dual_jbl_sound_[A-Za-z0-9._-]+", value) is not None
    )


def safe_destination(value: Any) -> bool:
    """Validate one non-virtual runtime identity for private state."""
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9._-]+", value) is not None
        and not value.startswith("dual_jbl_sound_")
    )
