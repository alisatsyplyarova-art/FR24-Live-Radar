"""Daily archive maintenance scheduler; cleanup never runs on radar refresh."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Callable

from ..archive.capture_retention import (
    RawCaptureRetentionManager, RawCaptureRetentionPreview, RawCaptureRetentionResult,
)
from ..archive.retention import RetentionPreview, RetentionResult, TrackRetentionManager





@dataclass(frozen=True)
class ArchiveMaintenancePreview:
    tracks: RetentionPreview
    raw_captures: RawCaptureRetentionPreview

    @property
    def total_before_bytes(self) -> int:
        return self.tracks.total_before_bytes + self.raw_captures.total_before_bytes

    @property
    def total_after_bytes(self) -> int:
        return self.tracks.total_after_bytes + self.raw_captures.total_after_bytes

    @property
    def bytes_reclaimable(self) -> int:
        return self.tracks.bytes_reclaimable + self.raw_captures.bytes_reclaimable

    @property
    def records_removed(self) -> int:
        return self.tracks.records_removed + self.raw_captures.files_to_delete

    @property
    def files_to_rewrite(self) -> int:
        return self.tracks.files_to_rewrite + self.raw_captures.files_to_delete

    @property
    def files_to_delete(self) -> int:
        return self.raw_captures.files_to_delete

    @property
    def protected_flights(self) -> int:
        return self.tracks.protected_flights

    @property
    def warnings(self) -> tuple[str, ...]:
        return self.tracks.warnings + self.raw_captures.warnings


@dataclass(frozen=True)
class ArchiveMaintenanceResult:
    preview: ArchiveMaintenancePreview
    track_result: RetentionResult
    raw_capture_result: RawCaptureRetentionResult
    errors: tuple[str, ...]

    @property
    def backup_paths(self):
        return self.track_result.backup_paths


class ArchiveMaintenanceService:
    def __init__(
        self,
        manager: TrackRetentionManager,
        *,
        raw_capture_manager: RawCaptureRetentionManager | None = None,
        interval_seconds: float = 86400.0,
        auto_cleanup_enabled: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if not math.isfinite(interval_seconds) or interval_seconds < 3600:
            raise ValueError("Archive maintenance interval must be at least one hour")
        if not isinstance(auto_cleanup_enabled, bool):
            raise ValueError("auto_cleanup_enabled must be boolean")
        self.manager = manager
        self.raw_capture_manager = raw_capture_manager
        self.interval_seconds = interval_seconds
        self.auto_cleanup_enabled = auto_cleanup_enabled
        self.clock = clock
        self.next_run_at: datetime | None = None

    def preview(self):
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Maintenance clock must return timezone-aware datetime")
        moment = now.astimezone(timezone.utc)
        track_preview = self.manager.preview(now=moment)
        if self.raw_capture_manager is None:
            return track_preview
        raw_preview = self.raw_capture_manager.preview(now=moment)
        return ArchiveMaintenancePreview(track_preview, raw_preview)

    def run_now(self) -> RetentionResult | ArchiveMaintenanceResult:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Maintenance clock must return timezone-aware datetime")
        now = now.astimezone(timezone.utc)
        result = self._apply(now)
        self.next_run_at = now + timedelta(seconds=self.interval_seconds)
        return result

    def run_once(self) -> RetentionResult | ArchiveMaintenanceResult | None:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Maintenance clock must return timezone-aware datetime")
        now = now.astimezone(timezone.utc)
        if self.next_run_at is None:
            self.next_run_at = now + timedelta(seconds=self.interval_seconds)
            return None
        if now < self.next_run_at or not self.auto_cleanup_enabled:
            if now >= self.next_run_at:
                self.next_run_at = now + timedelta(seconds=self.interval_seconds)
            return None
        result = self._apply(now)
        if getattr(result, "errors", ()):
            self.next_run_at = now + timedelta(seconds=min(self.interval_seconds, 3600))
        else:
            self.next_run_at = now + timedelta(seconds=self.interval_seconds)
        return result

    def _apply(self, now: datetime) -> RetentionResult | ArchiveMaintenanceResult:
        track_result = self.manager.apply(now=now)
        if self.raw_capture_manager is None:
            return track_result
        raw_result = self.raw_capture_manager.apply(now=now)
        combined_preview = ArchiveMaintenancePreview(
            track_result.preview,
            raw_result.preview,
        )
        return ArchiveMaintenanceResult(
            preview=combined_preview,
            track_result=track_result,
            raw_capture_result=raw_result,
            errors=track_result.errors + raw_result.errors,
        )
