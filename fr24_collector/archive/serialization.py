"""Stable JSON serialization for domain objects."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from ..core.models import (
    AcquisitionSource, Aircraft, Confidence, FieldValue, Flight, FlightStatus, TrackPoint,
)


def _datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Archived datetime must include timezone")
    return parsed


def field_to_dict(value: FieldValue | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return {
        "value": value.value,
        "source": value.source.value,
        "confidence": value.confidence.value,
        "observed_at": value.observed_at.isoformat(),
        "updated_at": value.updated_at.isoformat(),
        "raw_value": value.raw_value,
    }


def field_from_dict(data: dict[str, Any] | None) -> FieldValue | None:
    if data is None:
        return None
    return FieldValue(
        value=data["value"],
        source=AcquisitionSource(data.get("source", "unknown")),
        confidence=Confidence(data.get("confidence", "unknown")),
        observed_at=_datetime(data["observed_at"]),
        updated_at=_datetime(data["updated_at"]),
        raw_value=data.get("raw_value"),
    )


def aircraft_to_dict(aircraft: Aircraft) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "entity_type": "aircraft",
        "icao24": aircraft.icao24,
        "registration": field_to_dict(aircraft.registration),
        "aircraft_type": field_to_dict(aircraft.aircraft_type),
        "description": field_to_dict(aircraft.description),
        "country_of_reg": field_to_dict(aircraft.country_of_reg),
        "image_records": aircraft.image_records,
        "flight_ids": sorted(aircraft.flight_ids),
        "first_seen": aircraft.first_seen.isoformat(),
        "last_seen": aircraft.last_seen.isoformat(),
        "icao24_metadata": field_to_dict(aircraft.icao24_metadata),
    }


def aircraft_from_dict(data: dict[str, Any]) -> Aircraft:
    if data.get("schema_version") != 1 or data.get("entity_type") != "aircraft":
        raise ValueError("Unsupported Aircraft archive schema")
    return Aircraft(
        icao24=data["icao24"],
        registration=field_from_dict(data.get("registration")),
        aircraft_type=field_from_dict(data.get("aircraft_type")),
        description=field_from_dict(data.get("description")),
        country_of_reg=field_from_dict(data.get("country_of_reg")),
        image_records=list(data.get("image_records", [])),
        flight_ids=set(data.get("flight_ids", [])),
        first_seen=_datetime(data["first_seen"]),
        last_seen=_datetime(data["last_seen"]),
        icao24_metadata=field_from_dict(data.get("icao24_metadata")),
    )


_FLIGHT_FIELD_NAMES = (
    "callsign", "flight_number", "registration", "aircraft_type",
    "origin", "destination", "latitude", "longitude", "altitude_ft",
    "ground_speed_kt", "track_deg", "vertical_speed_fpm", "squawk", "on_ground",
)


def flight_to_dict(flight: Flight) -> dict[str, Any]:
    result = {
        "schema_version": 1,
        "entity_type": "flight",
        "fr24_id": flight.fr24_id,
        "aircraft_icao24": flight.aircraft_icao24,
        "status": flight.status.value,
        "first_seen": flight.first_seen.isoformat(),
        "last_seen": flight.last_seen.isoformat() if flight.last_seen else None,
        "last_position_time": flight.last_position_time.isoformat() if flight.last_position_time else None,
        "last_livefeed_update": flight.last_livefeed_update.isoformat() if flight.last_livefeed_update else None,
        "last_details_update": flight.last_details_update.isoformat() if flight.last_details_update else None,
        "completed_at": flight.completed_at.isoformat() if flight.completed_at else None,
        "conflicts": flight.conflicts,
        "aircraft_icao24_metadata": field_to_dict(flight.aircraft_icao24_metadata),
        "field_metadata": {},
    }
    result["field_metadata"] = {name: field_to_dict(getattr(flight, name)) for name in _FLIGHT_FIELD_NAMES}
    return result


def flight_from_dict(data: dict[str, Any]) -> Flight:
    if data.get("schema_version") != 1 or data.get("entity_type") != "flight":
        raise ValueError("Unsupported Flight archive schema")
    metadata = data.get("field_metadata", {})
    kwargs = {name: field_from_dict(metadata.get(name)) for name in _FLIGHT_FIELD_NAMES}
    return Flight(
        fr24_id=data["fr24_id"],
        aircraft_icao24=data.get("aircraft_icao24"),
        status=FlightStatus(data.get("status", "unknown")),
        first_seen=_datetime(data["first_seen"]),
        last_seen=_datetime(data.get("last_seen")),
        last_position_time=_datetime(data.get("last_position_time")),
        last_livefeed_update=_datetime(data.get("last_livefeed_update")),
        last_details_update=_datetime(data.get("last_details_update")),
        completed_at=_datetime(data.get("completed_at")),
        conflicts=list(data.get("conflicts", [])),
        aircraft_icao24_metadata=field_from_dict(data.get("aircraft_icao24_metadata")),
        **kwargs,
    )


def track_point_to_dict(point: TrackPoint) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "fr24_id": point.fr24_id,
        "timestamp": point.timestamp.isoformat(),
        "latitude": point.latitude,
        "longitude": point.longitude,
        "source": point.source.value,
        "confidence": point.confidence.value,
        "altitude_ft": point.altitude_ft,
        "ground_speed_kt": point.ground_speed_kt,
        "track_deg": point.track_deg,
        "vertical_speed_fpm": point.vertical_speed_fpm,
        "on_ground": point.on_ground,
        "raw_value": point.raw_value,
    }


def track_point_from_dict(data: dict[str, Any]) -> TrackPoint:
    if data.get("schema_version") != 1:
        raise ValueError("Unsupported TrackPoint archive schema")
    return TrackPoint(
        fr24_id=data["fr24_id"],
        timestamp=_datetime(data["timestamp"]),
        latitude=data["latitude"],
        longitude=data["longitude"],
        source=AcquisitionSource(data.get("source", "unknown")),
        confidence=Confidence(data.get("confidence", "unknown")),
        altitude_ft=data.get("altitude_ft"),
        ground_speed_kt=data.get("ground_speed_kt"),
        track_deg=data.get("track_deg"),
        vertical_speed_fpm=data.get("vertical_speed_fpm"),
        on_ground=data.get("on_ground"),
        raw_value=data.get("raw_value"),
    )
