from datetime import datetime, timedelta, timezone
import unittest

from fr24_collector.archive.retention import RetentionPreview, RetentionResult
from fr24_collector.archive.capture_retention import RawCaptureRetentionPreview, RawCaptureRetentionResult
from fr24_collector.services.archive_maintenance import ArchiveMaintenanceService


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


class FakeManager:
    def __init__(self, *, errors=()):
        self.calls = []
        self.errors = tuple(errors)
    def preview(self, *, now):
        return now
    def apply(self, *, now):
        self.calls.append(now)
        preview = RetentionPreview(
            generated_at=now, cutoff=None, total_before_bytes=100,
            total_after_bytes=50, bytes_reclaimable=50, records_removed=1,
            files_to_rewrite=1, protected_flights=0, skipped_files=(),
            warnings=(), over_limit_after_cleanup=False,
        )
        return RetentionResult(preview, (), self.errors)


class ArchiveMaintenanceServiceTests(unittest.TestCase):
    def test_scheduled_cleanup_waits_until_daily_interval(self):
        current = [NOW]
        manager = FakeManager()
        service = ArchiveMaintenanceService(
            manager, interval_seconds=86400, auto_cleanup_enabled=True, clock=lambda: current[0],
        )
        self.assertIsNone(service.run_once())
        self.assertEqual(service.next_run_at, NOW + timedelta(days=1))
        current[0] += timedelta(days=1) - timedelta(seconds=1)
        self.assertIsNone(service.run_once())
        current[0] += timedelta(seconds=1)
        result = service.run_once()
        self.assertEqual(result.preview.bytes_reclaimable, 50)
        self.assertEqual(len(manager.calls), 1)
        self.assertEqual(service.next_run_at, current[0] + timedelta(days=1))

    def test_failed_cleanup_is_retried_after_one_hour(self):
        current = [NOW]
        manager = FakeManager(errors=("write failed",))
        service = ArchiveMaintenanceService(
            manager, interval_seconds=86400, auto_cleanup_enabled=True, clock=lambda: current[0],
        )
        service.run_once()
        current[0] += timedelta(days=1)
        result = service.run_once()
        self.assertEqual(result.errors, ("write failed",))
        self.assertEqual(service.next_run_at, current[0] + timedelta(hours=1))


    def test_scheduled_cleanup_is_opt_in(self):
        current = [NOW]
        manager = FakeManager()
        service = ArchiveMaintenanceService(
            manager, interval_seconds=86400, clock=lambda: current[0],
        )
        self.assertIsNone(service.run_once())
        current[0] += timedelta(days=2)
        self.assertIsNone(service.run_once())
        self.assertEqual(manager.calls, [])

    def test_combines_track_and_raw_capture_cleanup_results(self):
        class FakeRawManager:
            def preview(self, *, now):
                return RawCaptureRetentionPreview(
                    generated_at=now, cutoff=None, total_before_bytes=20,
                    total_after_bytes=10, bytes_reclaimable=10, files_to_delete=1,
                    protected_files=2, skipped_files=(), warnings=(),
                    over_limit_after_cleanup=False,
                )
            def apply(self, *, now):
                return RawCaptureRetentionResult(
                    preview=self.preview(now=now), deleted_paths=(), errors=(),
                )

        manager = FakeManager()
        service = ArchiveMaintenanceService(
            manager,
            raw_capture_manager=FakeRawManager(),
            auto_cleanup_enabled=True,
            interval_seconds=86400,
            clock=lambda: NOW,
        )
        preview = service.preview()
        self.assertEqual(preview.total_before_bytes, 120)
        self.assertEqual(preview.total_after_bytes, 60)
        self.assertEqual(preview.bytes_reclaimable, 60)
        self.assertEqual(preview.files_to_delete, 1)
        result = service.run_now()
        self.assertEqual(result.errors, ())
        self.assertEqual(result.preview.records_removed, 2)

    def test_manual_cleanup_resets_next_scheduled_run(self):
        manager = FakeManager()
        service = ArchiveMaintenanceService(manager, interval_seconds=86400, clock=lambda: NOW)
        result = service.run_now()
        self.assertEqual(result.preview.bytes_reclaimable, 50)
        self.assertEqual(service.next_run_at, NOW + timedelta(days=1))


if __name__ == "__main__":
    unittest.main()
