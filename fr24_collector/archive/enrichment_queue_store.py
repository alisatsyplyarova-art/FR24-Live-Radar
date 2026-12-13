"""Atomic JSON persistence adapter for the FlightDetails enrichment queue."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .json_store import atomic_write_json, read_json


class EnrichmentQueueStore:
    SCHEMA_VERSION = 1

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        data = read_json(self.path)
        if not isinstance(data, dict) or data.get("schema_version") != self.SCHEMA_VERSION:
            raise ValueError(f"Unsupported enrichment queue state schema: {self.path}")
        if not isinstance(data.get("jobs"), list) or not isinstance(data.get("cache_until"), dict):
            raise ValueError(f"Invalid enrichment queue state structure: {self.path}")
        return data

    def save(self, state: dict[str, Any]) -> None:
        document = dict(state)
        document["schema_version"] = self.SCHEMA_VERSION
        atomic_write_json(self.path, document)
