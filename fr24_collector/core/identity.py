"""Identity linking rules. No automatic merge on uncertain identifiers."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .models import Aircraft, Flight, normalize_icao24


class LinkResult(str, Enum):
    LINKED = "linked"
    ALREADY_LINKED = "already_linked"
    MISSING_ICAO24 = "missing_icao24"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class IdentityDecision:
    result: LinkResult
    fr24_id: str
    aircraft_icao24: str | None
    reason: str


def link_flight_to_aircraft(flight: Flight, aircraft: Aircraft) -> IdentityDecision:
    """Link only when Flight has the same validated ICAO24 as Aircraft."""
    candidate = flight.aircraft_icao24
    if candidate is None:
        return IdentityDecision(
            LinkResult.MISSING_ICAO24, flight.fr24_id, aircraft.icao24,
            "Flight has no verified ICAO24; automatic linking is forbidden.",
        )
    candidate = normalize_icao24(candidate)
    if candidate != aircraft.icao24:
        conflict = {
            "type": "icao24_mismatch",
            "flight_icao24": candidate,
            "aircraft_icao24": aircraft.icao24,
            "action": "manual_review_required",
        }
        if conflict not in flight.conflicts:
            flight.conflicts.append(conflict)
        return IdentityDecision(
            LinkResult.CONFLICT, flight.fr24_id, aircraft.icao24,
            "ICAO24 mismatch; entities were not merged.",
        )
    if flight.fr24_id in aircraft.flight_ids:
        return IdentityDecision(
            LinkResult.ALREADY_LINKED, flight.fr24_id, aircraft.icao24,
            "Relationship already exists.",
        )
    aircraft.flight_ids.add(flight.fr24_id)
    return IdentityDecision(
        LinkResult.LINKED, flight.fr24_id, aircraft.icao24,
        "Linked by matching validated ICAO24.",
    )
