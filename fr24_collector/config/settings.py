"""Versioned JSON settings with validation and atomic persistence.

Secrets are intentionally rejected from the settings document. Authentication
material must be supplied by a separate protected runtime mechanism.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any
from urllib.parse import urlsplit


SCHEMA_VERSION = 1
DEFAULT_SETTINGS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "general": {"language": "ru", "theme": "system", "start_minimized": False},
    "fr24": {"livefeed_interval_seconds": 10, "timeout_seconds": 20},
    "radar": {"areas": []},
    "map": {\n        "provider": "openstreetmap",\n        "tile_url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",\n        "attribution": "© OpenStreetMap contributors",\n        "style": "default",\n        "max_zoom": 19,\n        "tile_cache_limit_mb": 512,\n    },
    "archive": {
        "track_retention_days": 90,
        "track_retention_unlimited": False,
        "max_size_gb": 20,
        "raw_capture_retention_days": 14,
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
    if not isinstance(interval, (int, float)) or isinstance(interval, bool) or interval < 1:
        raise SettingsError("livefeed_interval_seconds must be >= 1")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout < 1:
        raise SettingsError("timeout_seconds must be >= 1")
    map_settings = data.get("map", {})
    if not isinstance(map_settings, dict):
        raise SettingsError("map settings must be an object")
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
    cache_limit = map_settings.get("tile_cache_limit_mb", 512)
    if not isinstance(cache_limit, int) or isinstance(cache_limit, bool) or not 32 <= cache_limit <= 4096:
        raise SettingsError("map.tile_cache_limit_mb must be between 32 and 4096")
    archive = data.get("archive", {})
    if not isinstance(archive, dict):
        raise SettingsError("archive settings must be an object")
    retention = archive.get("track_retention_days", 90)
    if not isinstance(retention, int) or isinstance(retention, bool) or retention < 1:
        raise SettingsError("track_retention_days must be a positive integer")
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
