"""Field-aware upsert helpers for existing file-backed domain entities."""
from __future__ import annotations

from .merge import merge_field
from .models import Aircraft, Flight, FlightStatus


_FLIGHT_PRIORITIES = {
    "flight_number": {"flight_details": 20, "extra_flight_info": 10},
    "registration": {"flight_details": 20, "extra_flight_info": 10},
    "aircraft_type": {"flight_details": 20, "extra_flight_info": 10},
    "origin": {"flight_details": 20, "extra_flight_info": 10},
    "destination": {"flight_details": 20, "extra_flight_info": 10},
    "callsign": {"live_feed": 20, "flight_details": 10},
    "latitude": {"live_feed": 20, "flight_details": 10},
    "longitude": {"live_feed": 20, "flight_details": 10},
    "altitude_ft": {"live_feed": 20, "flight_details": 10},
    "ground_speed_kt": {"live_feed": 20, "flight_details": 10},
    "track_deg": {"live_feed": 20, "flight_details": 10},
    "vertical_speed_fpm": {"live_feed": 20, "flight_details": 10, "extra_flight_info": 10},
    "squawk": {"live_feed": 20, "flight_details": 10, "extra_flight_info": 10},
    "on_ground": {"live_feed": 20, "flight_details": 10},
}

_AIRCRAFT_PRIORITIES = {
    "registration": {"flight_details": 20, "extra_flight_info": 10},
    "aircraft_type": {"flight_details": 20, "extra_flight_info": 10},
    "description": {"flight_details": 20},
    "country_of_reg": {"flight_details": 20, "extra_flight_info": 10},
}


def _max_time(left, right):
    if left is None:
        return right
    if right is None:
        return left
    return max(left, right)


def merge_flight(existing: Flight, incoming: Flight) -> Flight:
    """Merge an observation without replacing verified identity on conflict."""
    if existing.fr24_id != incoming.fr24_id:
        raise ValueError("Cannot merge different FR24 flight IDs")
    for name, priorities in _FLIGHT_PRIORITIES.items():
        decision = merge_field(
            getattr(existing, name),
            getattr(incoming, name),
            source_priority=priorities,
        )
        setattr(existing, name, decision.value)
        if decision.conflict is not None and decision.conflict not in existing.conflicts:
            existing.conflicts.append(decision.conflict)

    current_icao = existing.aircraft_icao24
    incoming_icao = incoming.aircraft_icao24
    if current_icao is None and incoming_icao is not None:
        existing.aircraft_icao24 = incoming_icao
        existing.aircraft_icao24_metadata = incoming.aircraft_icao24_metadata
    elif current_icao is not None and incoming_icao is not None and current_icao != incoming_icao:
        conflict = {
            "type": "icao24_identity_conflict",
            "existing_icao24": current_icao,
            "incoming_icao24": incoming_icao,
            "action": "manual_review_required",
        }
        if conflict not in existing.conflicts:
            existing.conflicts.append(conflict)
    elif existing.aircraft_icao24_metadata is None:
        existing.aircraft_icao24_metadata = incoming.aircraft_icao24_metadata

    existing.first_seen = min(existing.first_seen, incoming.first_seen)
    existing.last_seen = _max_time(existing.last_seen, incoming.last_seen)
    existing.last_position_time = _max_time(existing.last_position_time, incoming.last_position_time)
    existing.last_livefeed_update = _max_time(existing.last_livefeed_update, incoming.last_livefeed_update)
    existing.last_details_update = _max_time(existing.last_details_update, incoming.last_details_update)
    if existing.status is not FlightStatus.COMPLETED and incoming.status is FlightStatus.ACTIVE:
        existing.status = FlightStatus.ACTIVE
    for conflict in incoming.conflicts:
        if conflict not in existing.conflicts:
            existing.conflicts.append(conflict)
    return existing


def merge_aircraft(existing: Aircraft, incoming: Aircraft) -> Aircraft:
    """Merge metadata only when both records share the same ICAO24 identity."""
    if existing.icao24 != incoming.icao24:
        raise ValueError("Cannot merge different ICAO24 aircraft")
    for name, priorities in _AIRCRAFT_PRIORITIES.items():
        decision = merge_field(
            getattr(existing, name),
            getattr(incoming, name),
            source_priority=priorities,
        )
        setattr(existing, name, decision.value)
    if existing.icao24_metadata is None:
        existing.icao24_metadata = incoming.icao24_metadata
    existing.flight_ids.update(incoming.flight_ids)
    existing.first_seen = min(existing.first_seen, incoming.first_seen)
    existing.last_seen = max(existing.last_seen, incoming.last_seen)
    known_urls = {
        item.get("url") for item in existing.image_records if item.get("url")
    }
    for item in incoming.image_records:
        url = item.get("url")
        if url and url not in known_urls:
            existing.image_records.append(item)
            known_urls.add(url)
    return existing
