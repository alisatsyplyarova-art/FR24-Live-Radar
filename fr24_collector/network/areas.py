"""Validated radar-area definitions and fair due-area scheduling."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
import threading
from typing import Iterable


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Radar area timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass
class RadarArea:
    area_id: str
    name: str
    latitude: float
    longitude: float
    radius_km: float
    interval_seconds: float = 10.0
    priority: int = 0
    enabled: bool = True
    last_requested_at: datetime | None = None
    last_success_at: datetime | None = None
    next_due_at: datetime | None = None
    consecutive_failures: int = 0

    def __post_init__(self) -> None:
        if not self.area_id.strip():
            raise ValueError("area_id must not be empty")
        numeric_values = (self.latitude, self.longitude, self.radius_km, self.interval_seconds)
        if any(not math.isfinite(value) for value in numeric_values):
            raise ValueError("Radar area numeric values must be finite")
        if not (-90 <= self.latitude <= 90):
            raise ValueError("latitude out of range")
        if not (-180 <= self.longitude <= 180):
            raise ValueError("longitude out of range")
        if not (0 < self.radius_km <= 20000):
            raise ValueError("radius_km out of range")
        if self.interval_seconds < 1:
            raise ValueError("interval_seconds must be >= 1")
        if self.last_requested_at:
            self.last_requested_at = _utc(self.last_requested_at)
        if self.last_success_at:
            self.last_success_at = _utc(self.last_success_at)
        if self.next_due_at:
            self.next_due_at = _utc(self.next_due_at)


class LiveFeedScheduler:
    """Select due areas by priority, then oldest request to avoid starvation."""
    def __init__(self, areas: Iterable[RadarArea] = ()) -> None:
        area_list = list(areas)
        self._areas = {area.area_id: area for area in area_list}
        if len(self._areas) != len(area_list):
            raise ValueError("Duplicate area_id")
        self._lock = threading.RLock()

    @property
    def areas(self) -> tuple[RadarArea, ...]:
        with self._lock:
            return tuple(self._areas.values())

    def add_or_update(self, area: RadarArea) -> None:
        with self._lock:
            self._areas[area.area_id] = area

    def next_due(self, now: datetime | None = None) -> RadarArea | None:
        moment = _utc(now or datetime.now(timezone.utc))
        with self._lock:
            due = [
                area for area in self._areas.values()
                if area.enabled and (area.next_due_at is None or area.next_due_at <= moment)
            ]
            if not due:
                return None
            return min(
                due,
                key=lambda area: (
                    -area.priority,
                    area.last_requested_at or datetime.min.replace(tzinfo=timezone.utc),
                    area.area_id,
                ),
            )

    def mark_requested(self, area_id: str, at: datetime | None = None) -> None:
        moment = _utc(at or datetime.now(timezone.utc))
        with self._lock:
            area = self._areas[area_id]
            area.last_requested_at = moment
            area.next_due_at = moment + timedelta(seconds=area.interval_seconds)

    def mark_success(self, area_id: str, at: datetime | None = None) -> None:
        moment = _utc(at or datetime.now(timezone.utc))
        with self._lock:
            area = self._areas[area_id]
            area.last_success_at = moment
            area.consecutive_failures = 0

    def mark_failure(self, area_id: str, *, retry_after_seconds: float, at: datetime | None = None) -> None:
        moment = _utc(at or datetime.now(timezone.utc))
        if not math.isfinite(retry_after_seconds) or retry_after_seconds < 0:
            raise ValueError("retry_after_seconds must be finite and non-negative")
        with self._lock:
            area = self._areas[area_id]
            area.consecutive_failures += 1
            area.next_due_at = moment + timedelta(seconds=retry_after_seconds)
