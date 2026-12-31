"""Shared errors for owned PCM bridge support modules."""


class PcmBridgeError(RuntimeError):
    """Represent a safe bridge startup, streaming, or cleanup failure."""
