from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.capture_store import RawCaptureStore
from fr24_collector.archive.capture_retention import (
    RawCaptureRetentionManager, RawCaptureRetentionPolicy,
)


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


class RawCaptureRetentionTests(unittest.TestCase):
    def test_only_old_processed_captures_are_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RawCaptureStore(directory)
            old = store.save(b"old-processed", request_index=1, captured_at=NOW - timedelta(days=90))
            recent = store.save(b"recent-processed", request_index=2, captured_at=NOW - timedelta(days=2))
            failed = store.save(b"old-failed", request_index=3, captured_at=NOW - timedelta(days=90))
            pending = store.save(b"old-pending", request_index=4, captured_at=NOW - timedelta(days=90))
            store.mark_processed(old, decoder_version="test")
            store.mark_processed(recent, decoder_version="test")
            store.mark_failed(failed, "decode error")
            manager = RawCaptureRetentionManager(
                capture_store=store,
                policy=RawCaptureRetentionPolicy(max_age_days=30),
            )
            preview = manager.preview(now=NOW)
            self.assertEqual(preview.files_to_delete, 1)
            self.assertEqual(preview.protected_files, 2)
            result = manager.apply(now=NOW)
            self.assertEqual(result.errors, ())
            self.assertFalse((Path(directory) / old.relative_path).exists())
            self.assertTrue((Path(directory) / recent.relative_path).exists())
            self.assertTrue((Path(directory) / failed.relative_path).exists())
            self.assertTrue((Path(directory) / pending.relative_path).exists())
            self.assertEqual(store.registry.get(old.relative_path).status, "deleted")

    def test_unregistered_and_hash_mismatched_captures_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RawCaptureStore(directory)
            record = store.save(b"original", request_index=1, captured_at=NOW - timedelta(days=90))
            store.mark_processed(record, decoder_version="test")
            path = Path(directory) / record.relative_path
            path.write_bytes(b"changed")
            unknown = Path(directory) / "manual_unknown.bin"
            unknown.write_bytes(b"unknown")
            manager = RawCaptureRetentionManager(
                capture_store=store,
                policy=RawCaptureRetentionPolicy(max_age_days=1),
            )
            preview = manager.preview(now=NOW)
            self.assertEqual(preview.files_to_delete, 0)
            self.assertTrue(path.exists())
            self.assertTrue(unknown.exists())
            self.assertTrue(preview.warnings)

    def test_size_limit_removes_oldest_processed_only(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RawCaptureStore(directory)
            oldest = store.save(b"A" * 100, request_index=1, captured_at=NOW - timedelta(days=20))
            newest = store.save(b"B" * 100, request_index=2, captured_at=NOW - timedelta(days=10))
            pending = store.save(b"P" * 100, request_index=3, captured_at=NOW - timedelta(days=30))
            store.mark_processed(oldest, decoder_version="test")
            store.mark_processed(newest, decoder_version="test")
            manager = RawCaptureRetentionManager(
                capture_store=store,
                policy=RawCaptureRetentionPolicy(max_age_days=None, max_size_bytes=250),
            )
            preview = manager.preview(now=NOW)
            self.assertEqual(preview.files_to_delete, 1)
            result = manager.apply(now=NOW)
            self.assertEqual(result.errors, ())
            self.assertFalse((Path(directory) / oldest.relative_path).exists())
            self.assertTrue((Path(directory) / newest.relative_path).exists())
            self.assertTrue((Path(directory) / pending.relative_path).exists())


if __name__ == "__main__":
    unittest.main()
