"""Crash-conscious JSON and JSONL file helpers."""
from __future__ import annotations

import hashlib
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



def recover_jsonl_tail(
    path: str | Path,
    *,
    quarantine_directory: str | Path | None = None,
) -> Path | None:
    """Recover only an incomplete final JSONL record after preserving the original.

    Complete malformed lines are treated as middle corruption and are never
    truncated. The original file is copied to quarantine and SHA-256 verified
    before the repaired content atomically replaces it.
    """
    target = Path(path)
    if not target.exists():
        return None
    quarantine = Path(quarantine_directory) if quarantine_directory else target.parent / "quarantine"
    lock = _lock_for(target)
    with lock:
        try:
            original = target.read_bytes()
        except OSError as exc:
            raise ArchiveError(f"Cannot read JSONL file for recovery {target}: {exc}") from exc
        if not original:
            return None

        has_final_newline = original.endswith(b"\n")
        complete_prefix = original if has_final_newline else original[: original.rfind(b"\n") + 1]
        complete_records: list[dict[str, Any]] = []
        try:
            for line_number, raw_line in enumerate(complete_prefix.splitlines(), 1):
                item = json.loads(raw_line.decode("utf-8"))
                if not isinstance(item, dict):
                    raise ValueError("JSONL record must be an object")
                complete_records.append(item)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise ArchiveError(
                f"Middle/complete-line corruption at {target}:{line_number}; original left untouched: {exc}"
            ) from exc

        if has_final_newline:
            return None

        tail = original[len(complete_prefix):]
        if not tail:
            return None
        append_newline = False
        try:
            final_item = json.loads(tail.decode("utf-8"))
            if not isinstance(final_item, dict):
                raise ValueError("JSONL record must be an object")
            append_newline = True
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            append_newline = False

        repaired = original + b"\n" if append_newline else complete_prefix
        quarantine.mkdir(parents=True, exist_ok=True)
        backup_fd, backup_name = tempfile.mkstemp(
            prefix=target.name + ".",
            suffix=".original",
            dir=quarantine,
        )
        backup_path = Path(backup_name)
        temp_path: Path | None = None
        try:
            with os.fdopen(backup_fd, "wb") as backup_stream:
                backup_stream.write(original)
                backup_stream.flush()
                os.fsync(backup_stream.fileno())
            original_hash = hashlib.sha256(original).digest()
            if hashlib.sha256(backup_path.read_bytes()).digest() != original_hash:
                raise ArchiveError(f"Quarantine copy verification failed for {target}")

            fd, temp_name = tempfile.mkstemp(
                prefix=target.name + ".",
                suffix=".recover.tmp",
                dir=target.parent,
            )
            temp_path = Path(temp_name)
            with os.fdopen(fd, "wb") as temp_stream:
                temp_stream.write(repaired)
                temp_stream.flush()
                os.fsync(temp_stream.fileno())
            os.replace(temp_path, target)
            return backup_path
        except Exception as exc:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            if isinstance(exc, ArchiveError):
                raise
            raise ArchiveError(f"JSONL recovery failed for {target}: {exc}") from exc


def atomic_replace_bytes(
    path: str | Path,
    content: bytes,
    *,
    backup_path: str | Path | None = None,
) -> Path | None:
    """Atomically replace a binary/text file, optionally preserving a verified original."""
    target = Path(path)
    if not isinstance(content, bytes):
        raise TypeError("content must be bytes")
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = Path(backup_path) if backup_path is not None else None
    lock = _lock_for(target)
    with lock:
        temp_path: Path | None = None
        backup_temp: Path | None = None
        backup_created = False
        try:
            fd, temp_name = tempfile.mkstemp(
                prefix=target.name + ".",
                suffix=".replace.tmp",
                dir=target.parent,
            )
            temp_path = Path(temp_name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if temp_path.read_bytes() != content:
                raise ArchiveError(f"Temporary replacement verification failed for {target}")

            if backup is not None and target.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                if backup.exists():
                    raise ArchiveError(f"Backup path already exists: {backup}")
                original = target.read_bytes()
                original_hash = hashlib.sha256(original).digest()
                backup_fd, backup_name = tempfile.mkstemp(
                    prefix=backup.name + ".",
                    suffix=".backup.tmp",
                    dir=backup.parent,
                )
                backup_temp = Path(backup_name)
                with os.fdopen(backup_fd, "wb") as stream:
                    stream.write(original)
                    stream.flush()
                    os.fsync(stream.fileno())
                if hashlib.sha256(backup_temp.read_bytes()).digest() != original_hash:
                    raise ArchiveError(f"Original backup verification failed for {target}")
                os.replace(backup_temp, backup)
                backup_temp = None
                backup_created = True

            os.replace(temp_path, target)
            temp_path = None
            return backup if backup_created else None
        except Exception as exc:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            if backup_temp is not None:
                backup_temp.unlink(missing_ok=True)
            if isinstance(exc, ArchiveError):
                raise
            raise ArchiveError(f"Atomic file replacement failed for {target}: {exc}") from exc
