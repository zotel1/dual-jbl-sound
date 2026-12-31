"""Shared error type for AirPlay supervisor support modules."""


class AirPlaySupervisorError(RuntimeError):
    """Represent a safe receiver supervisor or containment failure."""


class AirPlaySupervisorCancelled(AirPlaySupervisorError):
    """Represent an explicit, planned cancellation of a receiver session."""
