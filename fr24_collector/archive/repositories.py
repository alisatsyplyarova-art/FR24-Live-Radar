"""File-backed Aircraft, Flight and Track repositories."""
from __future__ import annotations

from pathlib import Path
import threading

from ..core.models import Aircraft, Flight, TrackPoint
from .json_store import ArchiveError, append_jsonl, atomic_write_json, read_json, read_jsonl, recover_jsonl_tail
from .serialization import (
    aircraft_from_dict, aircraft_to_dict, flight_from_dict, flight_to_dict,
    track_point_from_dict, track_point_to_dict,
)


class AircraftRepository:
    def __init__(self, root: str | Path):
        self.directory = Path(root) / "aircraft"

    def save(self, aircraft: Aircraft) -> Path:
        path = self.directory / f"{aircraft.icao24}.json"
        atomic_write_json(path, aircraft_to_dict(aircraft))
        return path

    def get(self, icao24: str) -> Aircraft:
        return aircraft_from_dict(read_json(self.directory / f"{icao24.strip().upper()}.json"))

    def get_optional(self, icao24: str) -> Aircraft | None:
        path = self.directory / f"{icao24.strip().upper()}.json"
        return aircraft_from_dict(read_json(path)) if path.exists() else None

    def list_all(self) -> list[Aircraft]:
        if not self.directory.exists():
            return []
        return [
            aircraft_from_dict(read_json(path))
            for path in sorted(self.directory.glob("*.json"))
        ]


class FlightRepository:
    def __init__(self, root: str | Path):
        self.directory = Path(root) / "flights"

    def save(self, flight: Flight) -> Path:
        path = self.directory / f"{flight.fr24_id}.json"
        atomic_write_json(path, flight_to_dict(flight))
        return path

    def get(self, fr24_id: str) -> Flight:
        return flight_from_dict(read_json(self.directory / f"{str(fr24_id).strip()}.json"))

    def get_optional(self, fr24_id: str) -> Flight | None:
        path = self.directory / f"{str(fr24_id).strip()}.json"
        return flight_from_dict(read_json(path)) if path.exists() else None

    def list_all(self) -> list[Flight]:
        if not self.directory.exists():
            return []
        return [
            flight_from_dict(read_json(path))
            for path in sorted(self.directory.glob("*.json"))
        ]


class TrackRepository:
    """Append-only track store; duplicate timestamps are never silently replaced."""
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.directory = self.root / "tracks"
        self.conflicts = self.root / "conflicts"
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()
        self._maintenance_lock = threading.RLock()

    @property
    def maintenance_lock(self) -> threading.RLock:
        """Exclusive lock shared by appends, reads and retention maintenance."""
        return self._maintenance_lock

    def _lock(self, fr24_id: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(fr24_id, threading.RLock())

    def append(self, point: TrackPoint) -> bool:
        path = self.directory / f"{point.fr24_id}.jsonl"
        conflict_path = self.conflicts / f"track_{point.fr24_id}.jsonl"
        with self._maintenance_lock, self._lock(point.fr24_id):
            if path.exists():
                recover_jsonl_tail(path, quarantine_directory=self.root / "quarantine")
            existing = read_jsonl(path) if path.exists() else []
            stamp = point.timestamp.isoformat()
            for item in existing:
                if item.get("timestamp") != stamp:
                    continue
                if item.get("latitude") == point.latitude and item.get("longitude") == point.longitude:
                    return False
                append_jsonl(conflict_path, {
                    "schema_version": 1,
                    "type": "track_timestamp_conflict",
                    "fr24_id": point.fr24_id,
                    "timestamp": stamp,
                    "existing": item,
                    "incoming": track_point_to_dict(point),
                })
                return False
            append_jsonl(path, track_point_to_dict(point))
            return True

    def list(self, fr24_id: str) -> list[TrackPoint]:
        path = self.directory / f"{str(fr24_id).strip()}.jsonl"
        if not path.exists():
            return []
        with self._maintenance_lock, self._lock(str(fr24_id).strip()):
            return [track_point_from_dict(item) for item in read_jsonl(path)]
