"""Retention for raw BIN captures; only verified processed captures are eligible."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path

from .capture_store import CaptureRecord, RawCaptureStore


@dataclass(frozen=True)
class RawCaptureRetentionPolicy:
    max_age_days: int | None = 14
    max_size_bytes: int | None = None

    def __post_init__(self) -> None:
        if self.max_age_days is not None and (
            not isinstance(self.max_age_days, int)
            or isinstance(self.max_age_days, bool)
            or self.max_age_days < 1
        ):
            raise ValueError("max_age_days must be None or a positive integer")
        if self.max_size_bytes is not None and (
            not isinstance(self.max_size_bytes, int)
            or isinstance(self.max_size_bytes, bool)
            or self.max_size_bytes < 1
        ):
            raise ValueError("max_size_bytes must be None or a positive integer")


@dataclass(frozen=True)
class RawCaptureRetentionPreview:
    generated_at: datetime
    cutoff: datetime | None
    total_before_bytes: int
    total_after_bytes: int
    bytes_reclaimable: int
    files_to_delete: int
    protected_files: int
    skipped_files: tuple[str, ...]
    warnings: tuple[str, ...]
    over_limit_after_cleanup: bool


@dataclass(frozen=True)
class RawCaptureRetentionResult:
    preview: RawCaptureRetentionPreview
    deleted_paths: tuple[Path, ...]
    errors: tuple[str, ...]


class RawCaptureRetentionManager:
    """Never deletes pending, failed, unregistered or hash-mismatched captures."""

    def __init__(
        self,
        *,
        capture_store: RawCaptureStore,
        policy: RawCaptureRetentionPolicy,
    ) -> None:
        self.capture_store = capture_store
        self.policy = policy
        self.directory = capture_store.directory

    def update_policy(self, policy: RawCaptureRetentionPolicy) -> None:
        with self.capture_store.maintenance_lock:
            self.policy = policy

    def _build_plan(self, now: datetime):
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        moment = now.astimezone(timezone.utc)
        cutoff = (
            moment - timedelta(days=self.policy.max_age_days)
            if self.policy.max_age_days is not None else None
        )
        total_before = sum(
            path.stat().st_size
            for path in self.directory.glob("*.bin")
            if path.is_file() and not path.is_symlink()
        )
        records = self.capture_store.registry.list_all()
        registered_paths = {record.relative_path for record in records}
        candidates: list[CaptureRecord] = []
        skipped: list[str] = []
        warnings: list[str] = []
        protected = 0

        for record in records:
            relative = Path(record.relative_path)
            if (
                "\\" in record.relative_path
                or ":" in record.relative_path
                or relative.is_absolute()
                or ".." in relative.parts
                or len(relative.parts) != 1
            ):
                skipped.append(record.relative_path)
                warnings.append(f"{record.relative_path}: unsafe registry path; preserved")
                continue
            path = self.directory / relative
            if record.status not in {"processed", "deleting"}:
                if record.status != "deleted":
                    protected += 1
                elif path.exists():
                    protected += 1
                    skipped.append(record.relative_path)
                    warnings.append(f"{record.relative_path}: registry says deleted but file still exists; preserved")
                continue
            if not path.exists():
                if record.status == "deleting":
                    candidates.append(record)
                else:
                    skipped.append(record.relative_path)
                    warnings.append(f"{record.relative_path}: registered capture is missing")
                continue
            if path.is_symlink() or path.suffix.lower() != ".bin":
                skipped.append(record.relative_path)
                warnings.append(f"{record.relative_path}: not a regular BIN file; preserved")
                continue
            try:
                content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                skipped.append(record.relative_path)
                warnings.append(f"{record.relative_path}: read failed: {exc}")
                continue
            if content_hash != record.sha256:
                skipped.append(record.relative_path)
                warnings.append(f"{record.relative_path}: SHA-256 mismatch; preserved")
                continue
            if record.status == "deleting" or (cutoff is not None and record.captured_at < cutoff):
                candidates.append(record)

        selected: list[CaptureRecord] = []
        selected_bytes = 0
        if self.policy.max_size_bytes is not None:
            projected = total_before
            age_candidates = [
                item for item in candidates
                if item.status == "deleting" or (cutoff is not None and item.captured_at < cutoff)
            ]
            for item in sorted(age_candidates, key=lambda item: item.captured_at):
                path = self.directory / item.relative_path
                size = path.stat().st_size if path.exists() else 0
                selected.append(item)
                selected_bytes += size
                projected -= size
            if projected > self.policy.max_size_bytes:
                remaining = [
                    item for item in records
                    if item.status == "processed"
                    and item.relative_path not in {x.relative_path for x in selected}
                    and item.relative_path not in {x.relative_path for x in skipped}
                ]
                remaining.sort(key=lambda item: item.captured_at)
                for item in remaining:
                    if projected <= self.policy.max_size_bytes:
                        break
                    path = self.directory / item.relative_path
                    if not path.is_file() or path.is_symlink():
                        continue
                    content = path.read_bytes()
                    if hashlib.sha256(content).hexdigest() != item.sha256:
                        continue
                    selected.append(item)
                    size = len(content)
                    selected_bytes += size
                    projected -= size
        else:
            selected = sorted(candidates, key=lambda item: item.captured_at)
            for item in selected:
                path = self.directory / item.relative_path
                selected_bytes += path.stat().st_size if path.exists() else 0

        total_after = max(0, total_before - selected_bytes)
        over_limit = (
            self.policy.max_size_bytes is not None
            and total_after > self.policy.max_size_bytes
        )
        if over_limit:
            warnings.append("Raw capture directory remains above size limit because unprocessed/unknown files are protected")
        preview = RawCaptureRetentionPreview(
            generated_at=moment,
            cutoff=cutoff,
            total_before_bytes=total_before,
            total_after_bytes=total_after,
            bytes_reclaimable=selected_bytes,
            files_to_delete=len(selected),
            protected_files=protected,
            skipped_files=tuple(skipped),
            warnings=tuple(warnings),
            over_limit_after_cleanup=over_limit,
        )
        return preview, selected

    def preview(self, *, now: datetime | None = None) -> RawCaptureRetentionPreview:
        with self.capture_store.maintenance_lock:
            preview, _ = self._build_plan(now or datetime.now(timezone.utc))
            return preview

    def apply(self, *, now: datetime | None = None) -> RawCaptureRetentionResult:
        with self.capture_store.maintenance_lock:
            preview, selected = self._build_plan(now or datetime.now(timezone.utc))
            deleted: list[Path] = []
            errors: list[str] = []
            for record in selected:
                path = self.directory / record.relative_path
                try:
                    if path.exists():
                        content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
                        if content_hash != record.sha256:
                            raise ValueError("SHA-256 changed after preview")
                        self.capture_store.registry.set_status(
                            record.relative_path, "deleting", at=preview.generated_at,
                        )
                        path.unlink()
                    self.capture_store.registry.set_status(
                        record.relative_path, "deleted", at=preview.generated_at,
                    )
                    deleted.append(path)
                except Exception as exc:
                    errors.append(f"{record.relative_path}: {type(exc).__name__}: {exc}")
            return RawCaptureRetentionResult(
                preview=preview,
                deleted_paths=tuple(deleted),
                errors=tuple(errors),
            )
