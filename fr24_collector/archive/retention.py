"""Previewable, backup-first track retention for JSONL archives."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path

from ..core.models import FlightStatus, require_utc
from .json_store import ArchiveError, atomic_replace_bytes
from .repositories import FlightRepository, TrackRepository


@dataclass(frozen=True)
class TrackRetentionPolicy:
    max_age_days: int | None = 90
    max_size_bytes: int | None = 20 * 1024**3
    protected_flight_ids: frozenset[str] = frozenset()
    protect_active_flights: bool = True

    def __post_init__(self) -> None:
        if self.max_age_days is not None and (
            isinstance(self.max_age_days, bool)
            or not isinstance(self.max_age_days, int)
            or self.max_age_days < 1
        ):
            raise ValueError("max_age_days must be None or a positive integer")
        if self.max_size_bytes is not None and (
            isinstance(self.max_size_bytes, bool)
            or not isinstance(self.max_size_bytes, int)
            or self.max_size_bytes < 1
        ):
            raise ValueError("max_size_bytes must be None or a positive integer")
        if not isinstance(self.protect_active_flights, bool):
            raise ValueError("protect_active_flights must be boolean")


@dataclass(frozen=True)
class RetentionPreview:
    generated_at: datetime
    cutoff: datetime | None
    total_before_bytes: int
    total_after_bytes: int
    bytes_reclaimable: int
    records_removed: int
    files_to_rewrite: int
    protected_flights: int
    skipped_files: tuple[str, ...]
    warnings: tuple[str, ...]
    over_limit_after_cleanup: bool


@dataclass(frozen=True)
class RetentionResult:
    preview: RetentionPreview
    backup_paths: tuple[Path, ...]
    errors: tuple[str, ...]


@dataclass
class _Record:
    timestamp: datetime
    raw_line: bytes
    removed: bool = False


@dataclass
class _FilePlan:
    path: Path
    original: bytes
    records: list[_Record]
    protected: bool = False

    @property
    def new_content(self) -> bytes:
        return b"".join(record.raw_line for record in self.records if not record.removed)

    @property
    def removed_count(self) -> int:
        return sum(1 for record in self.records if record.removed)


class TrackRetentionManager:
    """Manage only tracks/*.jsonl; Aircraft/Flight JSON and raw BIN are untouched."""

    def __init__(
        self,
        *,
        track_repository: TrackRepository,
        flight_repository: FlightRepository,
        root: str | Path,
        policy: TrackRetentionPolicy,
    ) -> None:
        self.track_repository = track_repository
        self.flight_repository = flight_repository
        self.root = Path(root)
        self.policy = policy
        self.track_directory = self.root / "tracks"
        self.backup_directory = self.root / "backups" / "retention"

    def update_policy(self, policy: TrackRetentionPolicy) -> None:
        if not isinstance(policy, TrackRetentionPolicy):
            raise TypeError("policy must be a TrackRetentionPolicy")
        with self.track_repository.maintenance_lock:
            self.policy = policy

    def update_policy(self, policy: TrackRetentionPolicy) -> None:
        with self.track_repository.maintenance_lock:
            self.policy = policy

    @staticmethod
    def _record_timestamp(record: dict) -> datetime:
        value = record.get("timestamp")
        if not isinstance(value, str) or not value:
            raise ValueError("track record has no ISO timestamp")
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("track timestamp must be timezone-aware")
        return timestamp.astimezone(timezone.utc)

    def _build_plan(self, now: datetime) -> tuple[RetentionPreview, list[_FilePlan]]:
        moment = require_utc(now, "now")
        cutoff = (
            moment - timedelta(days=self.policy.max_age_days)
            if self.policy.max_age_days is not None else None
        )
        protected_ids = set(self.policy.protected_flight_ids)
        if self.policy.protect_active_flights:
            protected_ids.update(
                flight.fr24_id
                for flight in self.flight_repository.list_all()
                if flight.status is FlightStatus.ACTIVE
            )

        plans: list[_FilePlan] = []
        warnings: list[str] = []
        skipped: list[str] = []
        total_before = 0
        protected_files: set[str] = set()
        age_removed_bytes = 0
        records_removed = 0

        if self.track_directory.exists():
            paths = sorted(self.track_directory.glob("*.jsonl"))
        else:
            paths = []

        for path in paths:
            try:
                original = path.read_bytes()
            except OSError as exc:
                skipped.append(path.name)
                warnings.append(f"{path.name}: read failed: {exc}")
                continue
            total_before += len(original)
            is_protected = path.stem in protected_ids
            if is_protected:
                protected_files.add(path.stem)

            if original and not original.endswith(b"\n"):
                skipped.append(path.name)
                warnings.append(f"{path.name}: incomplete final line; left untouched")
                plans.append(_FilePlan(path, original, [], protected=True))
                continue

            records: list[_Record] = []
            invalid_reason = None
            for line_number, raw_line in enumerate(original.splitlines(keepends=True), 1):
                try:
                    if not raw_line.endswith(b"\n"):
                        raise ValueError("line terminator missing")
                    data = json.loads(raw_line.decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("record must be a JSON object")
                    timestamp = self._record_timestamp(data)
                    records.append(_Record(timestamp, raw_line))
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                    invalid_reason = f"{path.name}:{line_number}: {exc}"
                    break

            if invalid_reason is not None:
                skipped.append(path.name)
                warnings.append(f"{invalid_reason}; complete file left untouched")
                plans.append(_FilePlan(path, original, [], protected=True))
                continue

            plan = _FilePlan(path, original, records, protected=is_protected)
            if not is_protected and cutoff is not None:
                for record in records:
                    if record.timestamp < cutoff:
                        record.removed = True
                        age_removed_bytes += len(record.raw_line)
                        records_removed += 1
            plans.append(plan)

        projected_size = total_before - age_removed_bytes
        if self.policy.max_size_bytes is not None and projected_size > self.policy.max_size_bytes:
            candidates = sorted(
                (
                    (record.timestamp, plan.path.name, index, plan, record)
                    for plan in plans if not plan.protected
                    for index, record in enumerate(plan.records)
                    if not record.removed
                ),
                key=lambda item: (item[0], item[1], item[2]),
            )
            for _, _, _, _, record in candidates:
                if projected_size <= self.policy.max_size_bytes:
                    break
                record.removed = True
                projected_size -= len(record.raw_line)
                records_removed += 1

        total_after = total_before
        files_to_rewrite = 0
        for plan in plans:
            new_size = len(plan.new_content) if not plan.protected else len(plan.original)
            total_after += new_size - len(plan.original)
            if not plan.protected and new_size != len(plan.original):
                files_to_rewrite += 1

        over_limit = (
            self.policy.max_size_bytes is not None
            and total_after > self.policy.max_size_bytes
        )
        if over_limit:
            warnings.append(
                "Archive remains above max_size_bytes because protected or unreadable tracks cannot be removed"
            )

        preview = RetentionPreview(
            generated_at=moment,
            cutoff=cutoff,
            total_before_bytes=total_before,
            total_after_bytes=total_after,
            bytes_reclaimable=max(0, total_before - total_after),
            records_removed=records_removed,
            files_to_rewrite=files_to_rewrite,
            protected_flights=len(protected_files),
            skipped_files=tuple(skipped),
            warnings=tuple(warnings),
            over_limit_after_cleanup=over_limit,
        )
        return preview, plans

    def preview(self, *, now: datetime | None = None) -> RetentionPreview:
        moment = now or datetime.now(timezone.utc)
        with self.track_repository.maintenance_lock:
            preview, _ = self._build_plan(moment)
            return preview

    def apply(self, *, now: datetime | None = None) -> RetentionResult:
        moment = now or datetime.now(timezone.utc)
        with self.track_repository.maintenance_lock:
            preview, plans = self._build_plan(moment)
            run_id = preview.generated_at.strftime("%Y%m%dT%H%M%S%fZ")
            backup_dir = self.backup_directory / run_id
            backups: list[Path] = []
            errors: list[str] = []
            for plan in plans:
                if plan.protected or plan.new_content == plan.original:
                    continue
                backup_path = backup_dir / plan.path.name
                try:
                    backup = atomic_replace_bytes(
                        plan.path,
                        plan.new_content,
                        backup_path=backup_path,
                    )
                    if backup is not None:
                        backups.append(backup)
                except Exception as exc:
                    errors.append(f"{plan.path.name}: {type(exc).__name__}: {exc}")
            return RetentionResult(
                preview=preview,
                backup_paths=tuple(backups),
                errors=tuple(errors),
            )
