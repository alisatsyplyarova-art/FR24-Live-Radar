"""Rebuildable manifest and search indexes derived from archive files."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from .json_store import atomic_write_json, read_json, read_jsonl


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _index_add(index: dict[str, list[str]], value: Any, relative_path: str) -> None:
    if value is None:
        return
    normalized = str(value).strip().casefold()
    if not normalized:
        return
    paths = index.setdefault(normalized, [])
    if relative_path not in paths:
        paths.append(relative_path)


def rebuild_archive_metadata(archive_root: str | Path) -> dict[str, Any]:
    """Scan source files and atomically rebuild manifest and derived indexes.

    Corrupt source files remain untouched and appear in the manifest with an
    invalid status. No source file is deleted or repaired by this operation.
    """
    root = Path(archive_root)
    entries: list[dict[str, Any]] = []
    indexes: dict[str, dict[str, list[str]]] = {
        name: {} for name in (
            "by_icao24", "by_fr24_id", "by_registration", "by_callsign",
        )
    }

    groups = (
        ("aircraft", root / "aircraft", "*.json"),
        ("flight", root / "flights", "*.json"),
        ("track", root / "tracks", "*.jsonl"),
    )
    for entity_type, directory, pattern in groups:
        if not directory.exists():
            continue
        for path in sorted(directory.glob(pattern)):
            relative = path.relative_to(root).as_posix()
            item: dict[str, Any] = {
                "relative_path": relative,
                "entity_type": entity_type,
                "entity_id": path.stem,
                "size_bytes": path.stat().st_size,
                "modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                "sha256": _sha256(path),
                "schema_version": None,
                "integrity_status": "valid",
            }
            try:
                if entity_type == "track":
                    records = read_jsonl(path)
                    item["record_count"] = len(records)
                    item["schema_version"] = records[0].get("schema_version") if records else 1
                    _index_add(indexes["by_fr24_id"], path.stem, relative)
                else:
                    data = read_json(path)
                    item["schema_version"] = data.get("schema_version")
                    if entity_type == "aircraft":
                        _index_add(indexes["by_icao24"], data.get("icao24"), relative)
                        metadata = data.get("registration") or {}
                        _index_add(indexes["by_registration"], metadata.get("value"), relative)
                    else:
                        _index_add(indexes["by_fr24_id"], data.get("fr24_id"), relative)
                        _index_add(indexes["by_icao24"], data.get("aircraft_icao24"), relative)
                        metadata = data.get("field_metadata") or {}
                        for name in ("registration", "callsign"):
                            field = metadata.get(name) or {}
                            _index_add(indexes["by_" + name], field.get("value"), relative)
            except Exception as exc:
                item["integrity_status"] = "invalid"
                item["integrity_error"] = f"{type(exc).__name__}: {exc}"
            entries.append(item)

    manifest = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "file_count": len(entries),
        "files": entries,
    }
    index_document = {
        "schema_version": 1,
        "generated_at": manifest["generated_at"],
        "indexes": indexes,
    }
    atomic_write_json(root / "manifest.json", manifest)
    index_root = root / "indexes"
    for name, values in indexes.items():
        atomic_write_json(index_root / f"{name}.json", {
            "schema_version": 1,
            "generated_at": manifest["generated_at"],
            "entries": values,
        })
    return manifest
