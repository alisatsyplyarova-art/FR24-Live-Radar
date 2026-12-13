"""Explicit Flight lifecycle transitions."""
from __future__ import annotations

from datetime import datetime

from .models import Flight, FlightStatus, require_utc


_ALLOWED = {
    FlightStatus.NEW: {FlightStatus.ACTIVE, FlightStatus.UNKNOWN},
    FlightStatus.ACTIVE: {FlightStatus.STALE, FlightStatus.COMPLETED, FlightStatus.UNKNOWN},
    FlightStatus.STALE: {FlightStatus.ACTIVE, FlightStatus.COMPLETED, FlightStatus.UNKNOWN},
    FlightStatus.UNKNOWN: {FlightStatus.ACTIVE, FlightStatus.STALE, FlightStatus.COMPLETED},
    FlightStatus.COMPLETED: set(),
}


def transition_flight(
    flight: Flight,
    target: FlightStatus,
    *,
    explicit_completion: bool = False,
    at: datetime | None = None,
) -> None:
    """Apply a legal transition; completion requires explicit evidence."""
    if target == flight.status:
        return
    if target not in _ALLOWED[flight.status]:
        raise ValueError(f"Illegal Flight transition: {flight.status.value} -> {target.value}")
    if target is FlightStatus.COMPLETED and not explicit_completion:
        raise ValueError("Flight completion requires explicit FR24 completion evidence")
    if target is FlightStatus.COMPLETED:
        flight.completed_at = require_utc(at, "completed_at") if at else flight.completed_at
    flight.status = target
