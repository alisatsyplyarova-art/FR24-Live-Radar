"""Apply typed FlightDetails enrichment to existing Collector entities."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..core.merge import merge_field
from ..core.models import (
    AcquisitionSource, Aircraft, Confidence, FieldValue, Flight, TrackPoint,
    require_utc,
)
from .flight_details import FlightDetailsResult


@dataclass(frozen=True)
class FlightDetailsObservation:
    flight: Flight
    aircraft: Aircraft | None
    identity_linked: bool
    track_points: tuple[TrackPoint, ...]
    conflicts: tuple[dict[str, Any], ...]
    schedule_info: dict[str, Any]
    flight_progress: dict[str, Any]
    flight_plan: dict[str, Any]


_FIELD_PRIORITIES = {
    "flight_number": {"flight_details": 20, "extra_flight_info": 10, "live_feed": 0},
    "registration": {"flight_details": 20, "extra_flight_info": 10, "live_feed": 0},
    "aircraft_type": {"flight_details": 20, "extra_flight_info": 10, "live_feed": 0},
    "origin": {"flight_details": 20, "extra_flight_info": 10, "live_feed": 0},
    "destination": {"flight_details": 20, "extra_flight_info": 10, "live_feed": 0},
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


def _observed_at(result: FlightDetailsResult) -> datetime:
    timestamp = result.flight_info.get("timestamp_ms") or result.flight_info.get("server_time_ms")
    if timestamp is not None:
        try:
            return datetime.fromtimestamp(timestamp / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    return datetime.now(timezone.utc)


def _merge(
    flight: Flight,
    name: str,
    value: Any,
    observed_at: datetime,
    *,
    raw_value: Any = None,
) -> None:
    if value is None:
        return
    if isinstance(value, str) and not value.strip():
        return
    incoming = FieldValue(
        value=value,
        source=AcquisitionSource.FLIGHT_DETAILS,
        confidence=Confidence.HIGH,
        observed_at=observed_at,
        updated_at=observed_at,
        raw_value=value if raw_value is None else raw_value,
    )
    current = getattr(flight, name)
    decision = merge_field(
        current,
        incoming,
        source_priority=_FIELD_PRIORITIES.get(name, {}),
    )
    setattr(flight, name, decision.value)
    if decision.conflict is not None and decision.conflict not in flight.conflicts:
        flight.conflicts.append(decision.conflict)


def _track_points(result: FlightDetailsResult) -> tuple[TrackPoint, ...]:
    points: list[TrackPoint] = []
    for item in result.flight_trail_list:
        timestamp = item.get("timestamp")
        if timestamp is None:
            continue
        try:
            points.append(TrackPoint(
                fr24_id=str(result.flight_id),
                timestamp=datetime.fromtimestamp(timestamp, tz=timezone.utc),
                latitude=item["latitude"],
                longitude=item["longitude"],
                source=AcquisitionSource.FLIGHT_DETAILS_TRAIL,
                confidence=Confidence.HIGH,
                altitude_ft=item.get("altitude_ft"),
                ground_speed_kt=float(item["ground_speed_kt"]) if item.get("ground_speed_kt") is not None else None,
                track_deg=float(item["track_deg"]) if item.get("track_deg") is not None and 0 <= item["track_deg"] < 360 else None,
                vertical_speed_fpm=item.get("vertical_speed_fpm"),
                raw_value=item,
            ))
        except (KeyError, OverflowError, OSError, TypeError, ValueError):
            continue

    info = result.flight_info
    lat, lon = info.get("latitude"), info.get("longitude")
    timestamp_ms = info.get("timestamp_ms") or info.get("server_time_ms")
    if lat is not None and lon is not None and timestamp_ms is not None:
        for item in result.position_buffer:
            try:
                points.append(TrackPoint(
                    fr24_id=str(result.flight_id),
                    timestamp=datetime.fromtimestamp(
                        timestamp_ms / 1000.0 - item["delta_ms"] / 1000.0,
                        tz=timezone.utc,
                    ),
                    latitude=lat - item["delta_lat"] * 1e-5,
                    longitude=lon - item["delta_lon"] * 1e-5,
                    source=AcquisitionSource.POSITION_BUFFER,
                    confidence=Confidence.HIGH,
                    raw_value=item,
                ))
            except (KeyError, OverflowError, OSError, TypeError, ValueError):
                continue
    points.sort(key=lambda point: point.timestamp)
    return tuple(points)


def apply_flight_details(
    flight: Flight,
    aircraft: Aircraft | None,
    result: FlightDetailsResult,
) -> FlightDetailsObservation:
    """Merge FlightDetails without allowing stale telemetry or ICAO conflicts to overwrite identity."""
    if flight.fr24_id != str(result.flight_id):
        raise ValueError(
            f"FlightDetails ID {result.flight_id} does not match Flight {flight.fr24_id}"
        )
    observed_at = require_utc(_observed_at(result), "observed_at")
    info = result.flight_info
    schedule = result.schedule_info
    plan = result.flight_plan

    _merge(flight, "flight_number", schedule.get("flight_number"), observed_at)
    _merge(flight, "callsign", info.get("callsign"), observed_at)
    _merge(flight, "registration", result.aircraft_info.get("registration"), observed_at)
    _merge(flight, "aircraft_type", result.aircraft_info.get("aircraft_type"), observed_at)
    _merge(flight, "origin", plan.get("departure"), observed_at)
    _merge(flight, "destination", plan.get("destination"), observed_at)
    _merge(flight, "latitude", info.get("latitude"), observed_at)
    _merge(flight, "longitude", info.get("longitude"), observed_at)
    _merge(flight, "altitude_ft", info.get("altitude_ft"), observed_at)
    _merge(flight, "ground_speed_kt", info.get("ground_speed_kt"), observed_at)
    _merge(flight, "track_deg", info.get("track_deg"), observed_at)
    _merge(flight, "vertical_speed_fpm", info.get("vertical_speed_fpm"), observed_at)
    _merge(
        flight, "squawk",
        str(info["squawk"]) if info.get("squawk") is not None else None,
        observed_at, raw_value=info.get("squawk"),
    )
    _merge(flight, "on_ground", info.get("on_ground"), observed_at)

    if flight.last_details_update is None or observed_at > flight.last_details_update:
        flight.last_details_update = observed_at
    if flight.last_seen is None or observed_at > flight.last_seen:
        flight.last_seen = observed_at
    if info.get("latitude") is not None and info.get("longitude") is not None:
        if flight.last_position_time is None or observed_at > flight.last_position_time:
            flight.last_position_time = observed_at

    candidate: Aircraft | None = aircraft
    identity_linked = False
    identity_conflict = False
    if result.icao_hex is not None:
        if flight.aircraft_icao24 not in (None, result.icao_hex):
            identity_conflict = True
            conflict = {
                "type": "flight_details_icao24_conflict",
                "existing_icao24": flight.aircraft_icao24,
                "incoming_icao24": result.icao_hex,
                "source": "flight_details",
                "action": "manual_review_required",
            }
            if conflict not in flight.conflicts:
                flight.conflicts.append(conflict)
        elif candidate is not None and candidate.icao24 != result.icao_hex:
            identity_conflict = True
            conflict = {
                "type": "aircraft_entity_icao24_conflict",
                "existing_icao24": candidate.icao24,
                "incoming_icao24": result.icao_hex,
                "source": "flight_details",
                "action": "manual_review_required",
            }
            if conflict not in flight.conflicts:
                flight.conflicts.append(conflict)
        else:
            if flight.aircraft_icao24 is None:
                flight.aircraft_icao24 = result.icao_hex
            if flight.aircraft_icao24_metadata is None:
                flight.aircraft_icao24_metadata = FieldValue(
                    result.icao_hex,
                    source=AcquisitionSource.FLIGHT_DETAILS,
                    confidence=Confidence.VERIFIED,
                    observed_at=observed_at,
                    updated_at=observed_at,
                    raw_value=result.icao_address,
                )
            if candidate is None:
                candidate = Aircraft(result.icao_hex)
            candidate.icao24_metadata = FieldValue(
                result.icao_hex,
                source=AcquisitionSource.FLIGHT_DETAILS,
                confidence=Confidence.VERIFIED,
                observed_at=observed_at,
                updated_at=observed_at,
                raw_value=result.icao_address,
            )
            candidate.flight_ids.add(flight.fr24_id)
            identity_linked = True

    if candidate is not None and not identity_conflict:
        aircraft_info = result.aircraft_info
        for name, value in (
            ("registration", aircraft_info.get("registration")),
            ("aircraft_type", aircraft_info.get("aircraft_type")),
            ("description", aircraft_info.get("full_description")),
            ("country_of_reg", str(aircraft_info["country_of_reg"]) if aircraft_info.get("country_of_reg") is not None else None),
        ):
            if value is None:
                continue
            incoming = FieldValue(
                value=value,
                source=AcquisitionSource.FLIGHT_DETAILS,
                confidence=Confidence.HIGH,
                observed_at=observed_at,
                updated_at=observed_at,
                raw_value=value,
            )
            current = getattr(candidate, name)
            priorities = {"flight_details": 20, "extra_flight_info": 10}
            decision = merge_field(current, incoming, source_priority=priorities)
            setattr(candidate, name, decision.value)

        for image in aircraft_info.get("images", ()):
            url = image.get("url") or image.get("large") or image.get("medium")
            if not url:
                continue
            if not any(item.get("url") == url for item in candidate.image_records):
                candidate.image_records.append({
                    **image,
                    "source": AcquisitionSource.FLIGHT_DETAILS.value,
                    "confidence": Confidence.HIGH.value,
                    "observed_at": observed_at.isoformat(),
                })
        if observed_at > candidate.last_seen:
            candidate.last_seen = observed_at

    return FlightDetailsObservation(
        flight=flight,
        aircraft=candidate,
        identity_linked=identity_linked,
        track_points=_track_points(result),
        conflicts=tuple(flight.conflicts),
        schedule_info=schedule,
        flight_progress=result.flight_progress,
        flight_plan=plan,
    )
