"""Map decoded LiveFeed observations into Collector domain entities."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math

from model import Feed

from ..core.identity import IdentityDecision, link_flight_to_aircraft
from ..core.models import (
    AcquisitionSource, Aircraft, Confidence, FieldValue, Flight, FlightStatus,
    TrackPoint, require_utc,
)
from .extra_flight_info import ExtraFlightInfo, parse_feed_extra_flight_info


@dataclass(frozen=True)
class FlightObservation:
    flight: Flight
    aircraft: Aircraft | None
    track_points: tuple[TrackPoint, ...]
    selected: bool
    fr24_data_source: int | None
    identity_decision: IdentityDecision | None
    diagnostics: tuple[str, ...]


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _field(
    value,
    *,
    source: AcquisitionSource,
    confidence: Confidence,
    observed_at: datetime,
    raw_value=None,
) -> FieldValue | None:
    if value is None:
        return None
    return FieldValue(
        value=value,
        source=source,
        confidence=confidence,
        observed_at=observed_at,
        updated_at=observed_at,
        raw_value=value if raw_value is None else raw_value,
    )


def _observation_time(feed: Feed) -> datetime | None:
    timestamp_ms = feed.field_15
    if timestamp_ms is None and feed.field_9 is not None:
        timestamp_ms = feed.field_9 * 1000
    if timestamp_ms is None:
        return None
    try:
        return datetime.fromtimestamp(timestamp_ms / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _valid_coordinate(value: float | None, *, latitude: bool) -> bool:
    if value is None or not math.isfinite(float(value)):
        return False
    return -90.0 <= value <= 90.0 if latitude else -180.0 <= value <= 180.0


def _track_points(
    feed: Feed,
    fr24_id: str,
    info: ExtraFlightInfo | None,
) -> tuple[TrackPoint, ...]:
    points: list[TrackPoint] = []
    for point in feed.track:
        if point.timestamp is None:
            continue
        try:
            timestamp = datetime.fromtimestamp(point.timestamp / 1000.0, tz=timezone.utc)
            is_current = point.raw_fields.get("kind") == "current"
            points.append(TrackPoint(
                fr24_id=fr24_id,
                timestamp=timestamp,
                latitude=point.latitude,
                longitude=point.longitude,
                source=AcquisitionSource.LIVE_FEED,
                confidence=Confidence.HIGH,
                altitude_ft=feed.field_5 if is_current else None,
                ground_speed_kt=float(feed.field_6) if is_current and feed.field_6 is not None else None,
                track_deg=float(feed.field_4) if is_current and feed.field_4 is not None else None,
                vertical_speed_fpm=info.vertical_speed_fpm if is_current and info else None,
                on_ground=bool(feed.field_10) if is_current and feed.field_10 is not None else None,
                raw_value={
                    "source_frame": point.source_frame,
                    "raw_fields": point.raw_fields,
                },
            ))
        except (OverflowError, OSError, ValueError):
            continue
    return tuple(points)


def adapt_livefeed_feed(feed: Feed, *, selected: bool = False) -> FlightObservation:
    """Create a Flight and optional Aircraft only from validated FR24 identity.

    The FR24 DataSource enum (feed.field_12) is distinct from the acquisition
    channel used in FieldValue provenance.
    """
    diagnostics: list[str] = []
    if feed.field_1 is None or int(feed.field_1) <= 0:
        raise ValueError("LiveFeed record has no valid positive FR24 flight ID")
    fr24_id = str(int(feed.field_1))
    observed_at = _observation_time(feed)
    if observed_at is None:
        observed_at = datetime.now(timezone.utc)
        diagnostics.append("Missing or invalid FR24 observation timestamp; local UTC time used")
    observed_at = require_utc(observed_at, "observed_at")

    info = parse_feed_extra_flight_info(feed)
    icao_hex = info.icao_hex if info else None
    if info and info.validation_errors:
        diagnostics.extend(info.validation_errors)
    if info and info.icao_address is None:
        diagnostics.append("No verified ICAO24 in ExtraFlightInfo; Aircraft entity not created")

    callsign = _text(feed.field_11)
    flight = Flight(
        fr24_id=fr24_id,
        aircraft_icao24=icao_hex,
        aircraft_icao24_metadata=_field(
            icao_hex, source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.VERIFIED, observed_at=observed_at,
            raw_value=info.icao_address if info else None,
        ),
        status=FlightStatus.ACTIVE,
        first_seen=observed_at,
        last_seen=observed_at,
        last_position_time=(
            observed_at
            if _valid_coordinate(feed.field_2, latitude=True)
            and _valid_coordinate(feed.field_3, latitude=False)
            else None
        ),
        last_livefeed_update=observed_at,
        callsign=_field(
            callsign, source=AcquisitionSource.LIVE_FEED,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        flight_number=_field(
            _text(info.flight_number) if info else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        registration=_field(
            _text(info.registration) if info else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        aircraft_type=_field(
            _text(info.aircraft_type) if info else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        origin=_field(
            _text(info.route.origin) if info else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        destination=_field(
            _text(info.route.destination) if info else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        latitude=_field(
            float(feed.field_2) if _valid_coordinate(feed.field_2, latitude=True) else None,
            source=AcquisitionSource.LIVE_FEED, confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        longitude=_field(
            float(feed.field_3) if _valid_coordinate(feed.field_3, latitude=False) else None,
            source=AcquisitionSource.LIVE_FEED, confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        altitude_ft=_field(
            feed.field_5, source=AcquisitionSource.LIVE_FEED,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        ground_speed_kt=_field(
            float(feed.field_6) if feed.field_6 is not None else None,
            source=AcquisitionSource.LIVE_FEED, confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        track_deg=_field(
            float(feed.field_4) if feed.field_4 is not None and 0 <= feed.field_4 < 360 else None,
            source=AcquisitionSource.LIVE_FEED, confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        vertical_speed_fpm=_field(
            info.vertical_speed_fpm if info else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
        ),
        squawk=_field(
            str(info.squawk) if info and info.squawk is not None else None,
            source=AcquisitionSource.EXTRA_FLIGHT_INFO,
            confidence=Confidence.HIGH, observed_at=observed_at,
            raw_value=info.squawk if info else None,
        ),
        on_ground=_field(
            bool(feed.field_10) if feed.field_10 is not None else None,
            source=AcquisitionSource.LIVE_FEED, confidence=Confidence.HIGH, observed_at=observed_at,
        ),
    )

    aircraft: Aircraft | None = None
    identity_decision: IdentityDecision | None = None
    if info and info.icao_address is not None:
        aircraft = Aircraft(
            icao24=info.icao_hex,
            registration=_field(
                _text(info.registration), source=AcquisitionSource.EXTRA_FLIGHT_INFO,
                confidence=Confidence.HIGH, observed_at=observed_at,
            ),
            aircraft_type=_field(
                _text(info.aircraft_type), source=AcquisitionSource.EXTRA_FLIGHT_INFO,
                confidence=Confidence.HIGH, observed_at=observed_at,
            ),
            country_of_reg=_field(
                str(info.country_of_reg) if info.country_of_reg is not None else None,
                source=AcquisitionSource.EXTRA_FLIGHT_INFO,
                confidence=Confidence.HIGH, observed_at=observed_at,
            ),
            first_seen=observed_at,
            last_seen=observed_at,
            icao24_metadata=_field(
                info.icao_hex, source=AcquisitionSource.EXTRA_FLIGHT_INFO,
                confidence=Confidence.VERIFIED, observed_at=observed_at,
                raw_value=info.icao_address,
            ),
        )
        identity_decision = link_flight_to_aircraft(flight, aircraft)

    track_points = _track_points(feed, fr24_id, info)
    if not track_points and flight.latitude is not None and flight.longitude is not None:
        diagnostics.append("No decodable historical/current track points were produced")
    return FlightObservation(
        flight=flight,
        aircraft=aircraft,
        track_points=track_points,
        selected=selected,
        fr24_data_source=feed.field_12,
        identity_decision=identity_decision,
        diagnostics=tuple(diagnostics),
    )
