"""Crash-conscious JSON and JSONL file helpers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any


class ArchiveError(RuntimeError):
    pass


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def atomic_write_json(path: str | Path, data: Any) -> None:
    """Write validated JSON to a sibling temp file, then atomically replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = _lock_for(target)
    with lock:
        fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            with temp_path.open("r", encoding="utf-8") as stream:
                json.load(stream)
            if target.exists():
                backup = target.with_suffix(target.suffix + ".bak")
                backup_temp = backup.with_suffix(backup.suffix + ".tmp")
                with target.open("rb") as source, backup_temp.open("wb") as destination:
                    while chunk := source.read(1024 * 1024):
                        destination.write(chunk)
                    destination.flush()
                    os.fsync(destination.fileno())
                os.replace(backup_temp, backup)
            os.replace(temp_path, target)
        except Exception as exc:
            temp_path.unlink(missing_ok=True)
            raise ArchiveError(f"Atomic JSON write failed for {target}: {exc}") from exc


def read_json(path: str | Path) -> Any:
    target = Path(path)
    try:
        with target.open("r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise ArchiveError(f"Cannot read JSON archive file {target}: {exc}") from exc


def append_jsonl(path: str | Path, record: dict[str, Any]) -> None:
    """Append one complete JSON record and newline under a per-file lock."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    lock = _lock_for(target)
    with lock:
        try:
            with target.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as exc:
            raise ArchiveError(f"Cannot append JSONL file {target}: {exc}") from exc


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    """Read complete JSONL lines; malformed lines are reported, never ignored."""
    target = Path(path)
    records: list[dict[str, Any]] = []
    try:
        with target.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.endswith("\n"):
                    raise ArchiveError(f"Incomplete final JSONL line at {target}:{line_number}")
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ArchiveError(f"Invalid JSONL at {target}:{line_number}: {exc}") from exc
                if not isinstance(item, dict):
                    raise ArchiveError(f"JSONL record must be an object at {target}:{line_number}")
                records.append(item)
    except OSError as exc:
        raise ArchiveError(f"Cannot read JSONL file {target}: {exc}") from exc
    return records
