"""File-backed registry and immutable storage for raw LiveFeed captures."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import threading
from typing import Any

from .json_store import ArchiveError, atomic_write_json, read_json


CAPTURE_REGISTRY_SCHEMA = 1
_CAPTURE_STATUSES = {"pending", "processed", "failed", "deleting", "deleted"}


@dataclass(frozen=True)
class CaptureRecord:
    relative_path: str
    sha256: str
    size_bytes: int
    captured_at: datetime
    request_index: int
    status: str = "pending"
    processed_at: datetime | None = None
    decoder_version: str | None = None
    error: str | None = None
    deleted_at: datetime | None = None


def _record_from_dict(data: dict[str, Any]) -> CaptureRecord:
    return CaptureRecord(
        relative_path=data["relative_path"],
        sha256=data["sha256"],
        size_bytes=int(data["size_bytes"]),
        captured_at=datetime.fromisoformat(data["captured_at"]),
        request_index=int(data["request_index"]),
        status=data.get("status", "pending"),
        processed_at=(
            datetime.fromisoformat(data["processed_at"])
            if data.get("processed_at") else None
        ),
        decoder_version=data.get("decoder_version"),
        error=data.get("error"),
        deleted_at=(
            datetime.fromisoformat(data["deleted_at"])
            if data.get("deleted_at") else None
        ),
    )


class CaptureRegistry:
    """Small JSON manifest; raw capture files remain immutable source artifacts."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._records: dict[str, CaptureRecord] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = read_json(self.path)
        if data.get("schema_version") != CAPTURE_REGISTRY_SCHEMA:
            raise ArchiveError("Unsupported raw capture registry schema")
        records = data.get("records")
        if not isinstance(records, list):
            raise ArchiveError("Capture registry records must be a list")
        loaded: dict[str, CaptureRecord] = {}
        for item in records:
            record = _record_from_dict(item)
            if record.status not in _CAPTURE_STATUSES:
                raise ArchiveError(f"Invalid capture status: {record.status}")
            if record.relative_path in loaded:
                raise ArchiveError(f"Duplicate capture registry path: {record.relative_path}")
            loaded[record.relative_path] = record
        self._records = loaded

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "schema_version": CAPTURE_REGISTRY_SCHEMA,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "records": [
                {
                    **asdict(record),
                    "captured_at": record.captured_at.isoformat(),
                    "processed_at": record.processed_at.isoformat() if record.processed_at else None,
                    "deleted_at": record.deleted_at.isoformat() if record.deleted_at else None,
                }
                for record in sorted(self._records.values(), key=lambda item: item.relative_path)
            ],
        }
        atomic_write_json(self.path, data)

    def register_pending(
        self,
        *,
        relative_path: str,
        sha256: str,
        size_bytes: int,
        captured_at: datetime,
        request_index: int,
    ) -> CaptureRecord:
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        if (
            not relative_path
            or "\\" in relative_path
            or ":" in relative_path
            or Path(relative_path).is_absolute()
            or ".." in Path(relative_path).parts
        ):
            raise ValueError("relative_path must be a safe relative path")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256.lower()):
            raise ValueError("sha256 must be a 64-character hexadecimal digest")
        if size_bytes < 0 or request_index < 0:
            raise ValueError("size_bytes and request_index must be non-negative")
        record = CaptureRecord(
            relative_path=relative_path,
            sha256=sha256.lower(),
            size_bytes=size_bytes,
            captured_at=captured_at.astimezone(timezone.utc),
            request_index=request_index,
        )
        with self._lock:
            if relative_path in self._records:
                raise ArchiveError(f"Capture is already registered: {relative_path}")
            self._records[relative_path] = record
            self._save()
        return record

    def set_status(
        self,
        relative_path: str,
        status: str,
        *,
        at: datetime | None = None,
        decoder_version: str | None = None,
        error: str | None = None,
    ) -> CaptureRecord:
        if status not in _CAPTURE_STATUSES:
            raise ValueError(f"Unsupported capture status: {status}")
        moment = at or datetime.now(timezone.utc)
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("Capture status timestamp must be timezone-aware")
        with self._lock:
            current = self._records.get(relative_path)
            if current is None:
                raise ArchiveError(f"Capture is not registered: {relative_path}")
            updated = CaptureRecord(
                relative_path=current.relative_path,
                sha256=current.sha256,
                size_bytes=current.size_bytes,
                captured_at=current.captured_at,
                request_index=current.request_index,
                status=status,
                processed_at=(
                    moment.astimezone(timezone.utc)
                    if status == "processed" else current.processed_at
                ),
                decoder_version=decoder_version or current.decoder_version,
                error=error,
                deleted_at=(
                    moment.astimezone(timezone.utc)
                    if status == "deleted" else current.deleted_at
                ),
            )
            self._records[relative_path] = updated
            self._save()
            return updated

    def list_all(self) -> list[CaptureRecord]:
        with self._lock:
            return sorted(self._records.values(), key=lambda item: item.captured_at)

    def get(self, relative_path: str) -> CaptureRecord | None:
        with self._lock:
            return self._records.get(relative_path)


class RawCaptureStore:
    """Persist exact HTTP response bodies before decoding; never mutates raw BIN files."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.registry = CaptureRegistry(self.directory / "capture_registry.json")
        self._lock = threading.RLock()

    @property
    def maintenance_lock(self) -> threading.RLock:
        return self._lock

    def save(
        self,
        body: bytes,
        *,
        request_index: int,
        captured_at: datetime | None = None,
    ) -> CaptureRecord:
        if not isinstance(body, bytes):
            raise TypeError("Raw capture body must be bytes")
        moment = captured_at or datetime.now(timezone.utc)
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        moment = moment.astimezone(timezone.utc)
        with self._lock:
            name = f"live_{moment.strftime('%Y%m%dT%H%M%S%fZ')}_r{request_index:08d}.bin"
            target = self.directory / name
            if target.exists():
                raise ArchiveError(f"Raw capture already exists: {target.name}")
            temporary = target.with_name(target.name + ".tmp")
            try:
                with temporary.open("xb") as stream:
                    stream.write(body)
                    stream.flush()
                    os.fsync(stream.fileno())
                if temporary.read_bytes() != body:
                    raise ArchiveError("Raw capture temporary file verification failed")
                os.replace(temporary, target)
            except Exception:
                temporary.unlink(missing_ok=True)
                raise
            return self.registry.register_pending(
                relative_path=name,
                sha256=hashlib.sha256(body).hexdigest(),
                size_bytes=len(body),
                captured_at=moment,
                request_index=request_index,
            )

    def mark_processed(
        self,
        record: CaptureRecord,
        *,
        decoder_version: str,
        at: datetime | None = None,
    ) -> CaptureRecord:
        with self._lock:
            return self.registry.set_status(
                record.relative_path,
                "processed",
                at=at,
                decoder_version=decoder_version,
            )

    def mark_failed(self, record: CaptureRecord, error: str, *, at: datetime | None = None) -> CaptureRecord:
        with self._lock:
            return self.registry.set_status(
                record.relative_path,
                "failed",
                at=at,
                error=error[:2000],
            )
