"""Versioned JSON settings with validation and atomic persistence.

Secrets are intentionally rejected from the settings document. Authentication
material must be supplied by a separate protected runtime mechanism.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any
from urllib.parse import urlsplit


SCHEMA_VERSION = 1
DEFAULT_SETTINGS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "general": {"language": "ru", "theme": "system", "start_minimized": False},
    "fr24": {"livefeed_interval_seconds": 10, "timeout_seconds": 20, "min_request_interval_seconds": 1.0, "har_path": ""},
    "radar": {"areas": []},
    "api": {"enabled": True, "host": "0.0.0.0", "port": 8767},
    "map": {
        "provider": "openstreetmap",
        "tile_url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "attribution": "© OpenStreetMap contributors",
        "style": "default",
        "max_zoom": 19,
        "flight_marker_max_age_seconds": 300,
        "tile_cache_limit_mb": 512,
        "flight_card_fields": {
            "callsign": True, "speed": True, "altitude": True,
            "origin": True, "destination": True, "flight_number": False,
            "aircraft_type": False, "registration": False, "icao24": False,
        },
    },
    "archive": {
        "track_retention_days": 90,
        "track_retention_unlimited": False,
        "max_size_gb": 20,
        "raw_capture_retention_days": 14,
        "raw_capture_retention_unlimited": False,
        "raw_capture_max_size_gb": 5,
        "auto_cleanup_enabled": False,
    },
    "enrichment": {"enabled": True, "max_concurrency": 1},
}

_SECRET_KEY_PARTS = ("cookie", "token", "password", "authorization", "secret", "api_key", "apikey")


class SettingsError(ValueError):
    """Raised when settings are malformed or unsafe."""


def _reject_secrets(value: Any, path: str = "settings") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(part in normalized for part in _SECRET_KEY_PARTS):
                raise SettingsError(f"Secret-like setting is forbidden: {path}.{key}")
            _reject_secrets(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secrets(child, f"{path}[{index}]")


def validate_settings(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise SettingsError("Settings root must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise SettingsError(f"Unsupported settings schema_version: {data.get('schema_version')!r}")
    _reject_secrets(data)
    fr24 = data.get("fr24", {})
    if not isinstance(fr24, dict):
        raise SettingsError("fr24 settings must be an object")
    interval = fr24.get("livefeed_interval_seconds", 10)
    timeout = fr24.get("timeout_seconds", 20)
    if not isinstance(interval, (int, float)) or isinstance(interval, bool) or not math.isfinite(interval) or interval < 1:
        raise SettingsError("livefeed_interval_seconds must be >= 1")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not math.isfinite(timeout) or timeout < 1:
        raise SettingsError("timeout_seconds must be finite and >= 1")
    min_interval = fr24.get("min_request_interval_seconds", 1.0)
    if not isinstance(min_interval, (int, float)) or isinstance(min_interval, bool) or not math.isfinite(min_interval) or min_interval < 0:
        raise SettingsError("min_request_interval_seconds must be finite and >= 0")
    har_path = fr24.get("har_path", "")
    if not isinstance(har_path, str):
        raise SettingsError("fr24.har_path must be a string")
    radar = data.get("radar", {})
    if not isinstance(radar, dict):
        raise SettingsError("radar settings must be an object")
    areas = radar.get("areas", [])
    if not isinstance(areas, list):
        raise SettingsError("radar.areas must be a list")
    seen_area_ids = set()
    for area in areas:
        if not isinstance(area, dict):
            raise SettingsError("Each radar area must be an object")
        area_id = area.get("area_id")
        if not isinstance(area_id, str) or not area_id.strip() or area_id in seen_area_ids:
            raise SettingsError("Radar area IDs must be non-empty and unique")
        seen_area_ids.add(area_id)
        if not isinstance(area.get("name"), str) or not area["name"].strip():
            raise SettingsError(f"Radar area {area_id} requires a name")
        if not isinstance(area.get("priority", 0), int) or isinstance(area.get("priority", 0), bool):
            raise SettingsError(f"Radar area {area_id} priority must be an integer")
        if not isinstance(area.get("enabled", True), bool):
            raise SettingsError(f"Radar area {area_id} enabled must be boolean")
        numeric = (area.get("latitude"), area.get("longitude"), area.get("radius_km"), area.get("interval_seconds", interval))
        if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) for value in numeric):
            raise SettingsError(f"Radar area {area_id} has invalid numeric values")
        latitude, longitude, radius, area_interval = numeric
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180 or not 0 < radius <= 20000 or area_interval < 1:
            raise SettingsError(f"Radar area {area_id} is outside allowed bounds")
    api_settings = data.get("api", {})
    if not isinstance(api_settings, dict):
        raise SettingsError("api settings must be an object")
    if not isinstance(api_settings.get("enabled", True), bool):
        raise SettingsError("api.enabled must be boolean")
    api_host = api_settings.get("host", "0.0.0.0")
    if not isinstance(api_host, str) or not api_host.strip() or len(api_host) > 255:
        raise SettingsError("api.host must be a non-empty host name or IP address")
    api_port = api_settings.get("port", 8767)
    if not isinstance(api_port, int) or isinstance(api_port, bool) or not 1 <= api_port <= 65535:
        raise SettingsError("api.port must be an integer between 1 and 65535")
    map_settings = data.get("map", {})
    if not isinstance(map_settings, dict):
        raise SettingsError("map settings must be an object")
    card_fields = map_settings.get("flight_card_fields", {})
    if not isinstance(card_fields, dict) or any(not isinstance(value, bool) for value in card_fields.values()):
        raise SettingsError("map.flight_card_fields must be an object of boolean values")
    provider = map_settings.get("provider", "openstreetmap")
    if provider not in {"openstreetmap", "custom"}:
        raise SettingsError("map.provider must be openstreetmap or custom")
    tile_url = map_settings.get("tile_url", DEFAULT_SETTINGS["map"]["tile_url"])
    parsed_tile_url = urlsplit(tile_url) if isinstance(tile_url, str) else None
    if parsed_tile_url is None or parsed_tile_url.scheme != "https" or not parsed_tile_url.netloc:
        raise SettingsError("map.tile_url must be a valid HTTPS URL")
    if any(token not in tile_url for token in ("{z}", "{x}", "{y}")):
        raise SettingsError("map.tile_url must include {z}, {x} and {y} placeholders")
    attribution = map_settings.get("attribution", DEFAULT_SETTINGS["map"]["attribution"])
    if not isinstance(attribution, str) or not attribution.strip() or len(attribution) > 500:
        raise SettingsError("map.attribution must be non-empty and <= 500 characters")
    max_zoom = map_settings.get("max_zoom", 19)
    if not isinstance(max_zoom, int) or isinstance(max_zoom, bool) or not 1 <= max_zoom <= 22:
        raise SettingsError("map.max_zoom must be an integer between 1 and 22")
    marker_max_age = map_settings.get("flight_marker_max_age_seconds", 300)
    if not isinstance(marker_max_age, int) or isinstance(marker_max_age, bool) or not 30 <= marker_max_age <= 3600:
        raise SettingsError("map.flight_marker_max_age_seconds must be between 30 and 3600")
    cache_limit = map_settings.get("tile_cache_limit_mb", 512)
    if not isinstance(cache_limit, int) or isinstance(cache_limit, bool) or not 32 <= cache_limit <= 4096:
        raise SettingsError("map.tile_cache_limit_mb must be between 32 and 4096")
    archive = data.get("archive", {})
    if not isinstance(archive, dict):
        raise SettingsError("archive settings must be an object")
    retention = archive.get("track_retention_days", 90)
    if not isinstance(retention, int) or isinstance(retention, bool) or retention < 1:
        raise SettingsError("track_retention_days must be a positive integer")
    unlimited = archive.get("track_retention_unlimited", False)
    if not isinstance(unlimited, bool):
        raise SettingsError("track_retention_unlimited must be boolean")
    max_size_gb = archive.get("max_size_gb", 20)
    if max_size_gb is not None and (
        not isinstance(max_size_gb, int) or isinstance(max_size_gb, bool) or max_size_gb < 1
    ):
        raise SettingsError("max_size_gb must be None or a positive integer")
    raw_capture_days = archive.get("raw_capture_retention_days", 14)
    if not isinstance(raw_capture_days, int) or isinstance(raw_capture_days, bool) or raw_capture_days < 1:
        raise SettingsError("raw_capture_retention_days must be a positive integer")
    raw_capture_unlimited = archive.get("raw_capture_retention_unlimited", False)
    if not isinstance(raw_capture_unlimited, bool):
        raise SettingsError("raw_capture_retention_unlimited must be boolean")
    raw_capture_max_size = archive.get("raw_capture_max_size_gb", 5)
    if (
        not isinstance(raw_capture_max_size, int)
        or isinstance(raw_capture_max_size, bool)
        or raw_capture_max_size < 1
    ):
        raise SettingsError("raw_capture_max_size_gb must be a positive integer")
    auto_cleanup = archive.get("auto_cleanup_enabled", False)
    if not isinstance(auto_cleanup, bool):
        raise SettingsError("archive.auto_cleanup_enabled must be boolean")
    protected_ids = archive.get("protected_flight_ids", [])
    if not isinstance(protected_ids, list) or any(
        not isinstance(identifier, str) or not identifier.strip()
        for identifier in protected_ids
    ):
        raise SettingsError("protected_flight_ids must be a list of non-empty FR24 ID strings")
    enrichment = data.get("enrichment", {})
    if not isinstance(enrichment, dict):
        raise SettingsError("enrichment settings must be an object")
    if not isinstance(enrichment.get("enabled", True), bool):
        raise SettingsError("enrichment.enabled must be boolean")
    concurrency = enrichment.get("max_concurrency", 1)
    if not isinstance(concurrency, int) or isinstance(concurrency, bool) or not 1 <= concurrency <= 8:
        raise SettingsError("enrichment.max_concurrency must be between 1 and 8")
    return data


def load_settings(path: str | Path) -> dict[str, Any]:
    target = Path(path)
    if not target.exists():
        return json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        with target.open("r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise SettingsError(f"Cannot read settings file {target}: {exc}") from exc
    return validate_settings(data)


def save_settings(path: str | Path, data: dict[str, Any]) -> None:
    validated = validate_settings(data)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(validated, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        with temporary.open("r", encoding="utf-8") as stream:
            json.load(stream)
        os.replace(temporary, target)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        finally:
            raise
