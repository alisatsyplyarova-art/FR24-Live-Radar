"""Validated domain models for physical aircraft, flights and track points.

All timestamps are timezone-aware UTC. FR24 identifiers are strings to avoid
mixing FR24 flight IDs with ICAO24 addresses or callsigns.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Generic, TypeVar


T = TypeVar("T")
_ICAO24_RE = re.compile(r"^[0-9A-F]{6}$")


class Confidence(str, Enum):
    VERIFIED = "verified"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNKNOWN = "unknown"


class AcquisitionSource(str, Enum):
    LIVE_FEED = "live_feed"
    EXTRA_FLIGHT_INFO = "extra_flight_info"
    FLIGHT_DETAILS = "flight_details"
    POSITION_BUFFER = "position_buffer"
    FLIGHT_DETAILS_TRAIL = "flight_details_trail"
    USER = "user"
    UNKNOWN = "unknown"


class FlightStatus(str, Enum):
    NEW = "new"
    ACTIVE = "active"
    STALE = "stale"
    COMPLETED = "completed"
    UNKNOWN = "unknown"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def require_utc(value: datetime, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{field_name} must be datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def normalize_icao24(value: str) -> str:
    normalized = value.strip().upper()
    if not _ICAO24_RE.fullmatch(normalized):
        raise ValueError("ICAO24 must contain exactly six hexadecimal characters")
    return normalized


@dataclass(frozen=True)
class FieldValue(Generic[T]):
    """A field value together with provenance and observation timestamps."""
    value: T
    source: AcquisitionSource = AcquisitionSource.UNKNOWN
    confidence: Confidence = Confidence.UNKNOWN
    observed_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    raw_value: Any | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observed_at", require_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "updated_at", require_utc(self.updated_at, "updated_at"))


@dataclass
class Aircraft:
    """Physical aircraft; identity is a verified ICAO24 address."""
    icao24: str
    registration: FieldValue[str] | None = None
    aircraft_type: FieldValue[str] | None = None
    description: FieldValue[str] | None = None
    country_of_reg: FieldValue[str] | None = None
    image_records: list[dict[str, Any]] = field(default_factory=list)
    flight_ids: set[str] = field(default_factory=set)
    first_seen: datetime = field(default_factory=utc_now)
    last_seen: datetime = field(default_factory=utc_now)
    icao24_metadata: FieldValue[str] | None = None

    def __post_init__(self) -> None:
        self.icao24 = normalize_icao24(self.icao24)
        self.first_seen = require_utc(self.first_seen, "first_seen")
        self.last_seen = require_utc(self.last_seen, "last_seen")
        self.flight_ids = {str(item) for item in self.flight_ids}


@dataclass
class Flight:
    """One specific flight; identity is FR24 flight ID, not callsign."""
    fr24_id: str
    aircraft_icao24: str | None = None
    callsign: FieldValue[str] | None = None
    flight_number: FieldValue[str] | None = None
    registration: FieldValue[str] | None = None
    aircraft_type: FieldValue[str] | None = None
    origin: FieldValue[str] | None = None
    destination: FieldValue[str] | None = None
    latitude: FieldValue[float] | None = None
    longitude: FieldValue[float] | None = None
    altitude_ft: FieldValue[int] | None = None
    ground_speed_kt: FieldValue[float] | None = None
    track_deg: FieldValue[float] | None = None
    vertical_speed_fpm: FieldValue[float] | None = None
    squawk: FieldValue[str] | None = None
    on_ground: FieldValue[bool] | None = None
    status: FlightStatus = FlightStatus.NEW
    first_seen: datetime = field(default_factory=utc_now)
    last_seen: datetime | None = None
    last_position_time: datetime | None = None
    last_livefeed_update: datetime | None = None
    last_details_update: datetime | None = None
    completed_at: datetime | None = None
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    aircraft_icao24_metadata: FieldValue[str] | None = None

    def __post_init__(self) -> None:
        self.fr24_id = str(self.fr24_id).strip()
        if not self.fr24_id:
            raise ValueError("FR24 ID must not be empty")
        if self.aircraft_icao24 is not None:
            self.aircraft_icao24 = normalize_icao24(self.aircraft_icao24)
        for name in (
            "first_seen", "last_seen", "last_position_time",
            "last_livefeed_update", "last_details_update", "completed_at",
        ):
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, require_utc(value, name))


@dataclass(frozen=True)
class TrackPoint:
    """Immutable WGS84 observation; source identity is retained."""
    fr24_id: str
    timestamp: datetime
    latitude: float
    longitude: float
    source: AcquisitionSource
    confidence: Confidence = Confidence.UNKNOWN
    altitude_ft: int | None = None
    ground_speed_kt: float | None = None
    track_deg: float | None = None
    vertical_speed_fpm: float | None = None
    on_ground: bool | None = None
    raw_value: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if not str(self.fr24_id).strip():
            raise ValueError("FR24 ID must not be empty")
        object.__setattr__(self, "fr24_id", str(self.fr24_id).strip())
        object.__setattr__(self, "timestamp", require_utc(self.timestamp, "timestamp"))
        if not (-90.0 <= float(self.latitude) <= 90.0):
            raise ValueError("Latitude must be between -90 and 90")
        if not (-180.0 <= float(self.longitude) <= 180.0):
            raise ValueError("Longitude must be between -180 and 180")
        if self.track_deg is not None and not (0.0 <= float(self.track_deg) < 360.0):
            raise ValueError("Track must be in [0, 360)")
