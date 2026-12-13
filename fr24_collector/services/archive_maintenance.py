"""Daily archive maintenance scheduler; cleanup never runs on radar refresh."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Callable

from ..archive.retention import RetentionResult, TrackRetentionManager


class ArchiveMaintenanceService:
    def __init__(
        self,
        manager: TrackRetentionManager,
        *,
        interval_seconds: float = 86400.0,
        auto_cleanup_enabled: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if not math.isfinite(interval_seconds) or interval_seconds < 3600:
            raise ValueError("Archive maintenance interval must be at least one hour")
        if not isinstance(auto_cleanup_enabled, bool):
            raise ValueError("auto_cleanup_enabled must be boolean")
        self.manager = manager
        self.interval_seconds = interval_seconds
        self.auto_cleanup_enabled = auto_cleanup_enabled
        self.clock = clock
        self.next_run_at: datetime | None = None

    def preview(self):
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Maintenance clock must return timezone-aware datetime")
        return self.manager.preview(now=now.astimezone(timezone.utc))

    def run_now(self) -> RetentionResult:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Maintenance clock must return timezone-aware datetime")
        now = now.astimezone(timezone.utc)
        result = self.manager.apply(now=now)
        self.next_run_at = now + timedelta(seconds=self.interval_seconds)
        return result

    def run_once(self) -> RetentionResult | None:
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
        result = self.manager.apply(now=now)
        if result.errors:
            self.next_run_at = now + timedelta(seconds=min(self.interval_seconds, 3600))
        else:
            self.next_run_at = now + timedelta(seconds=self.interval_seconds)
        return result
