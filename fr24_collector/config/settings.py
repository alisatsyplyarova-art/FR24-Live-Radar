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


SCHEMA_VERSION = 1
DEFAULT_SETTINGS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "general": {"language": "ru", "theme": "system", "start_minimized": False},
    "fr24": {"livefeed_interval_seconds": 10, "timeout_seconds": 20},
    "radar": {"areas": []},
    "map": {"provider": "unset", "style": "default", "tile_cache_limit_mb": 512},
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
