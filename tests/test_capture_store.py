from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.capture_store import RawCaptureStore, CaptureRegistry


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


class RawCaptureStoreTests(unittest.TestCase):
    def test_raw_body_is_saved_exactly_and_registry_tracks_processing(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RawCaptureStore(directory)
            body = b"\x00\x01\x80raw-livefeed-frame\xff"
            record = store.save(body, request_index=12, captured_at=NOW)
            capture_path = Path(directory) / record.relative_path
            self.assertEqual(capture_path.read_bytes(), body)
            self.assertEqual(record.status, "pending")
            processed = store.mark_processed(
                record, decoder_version="test-decoder", at=NOW,
            )
            self.assertEqual(processed.status, "processed")
            self.assertEqual(processed.decoder_version, "test-decoder")
            restored_registry = CaptureRegistry(Path(directory) / "capture_registry.json")
            restored = restored_registry.get(record.relative_path)
            self.assertEqual(restored.status, "processed")
            self.assertEqual(restored.sha256, record.sha256)

    def test_failed_decode_is_recorded_without_modifying_raw_file(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RawCaptureStore(directory)
            body = b"unparseable-but-preserved"
            record = store.save(body, request_index=1, captured_at=NOW)
            failed = store.mark_failed(record, "protobuf parse failed", at=NOW)
            self.assertEqual(failed.status, "failed")
            self.assertEqual((Path(directory) / record.relative_path).read_bytes(), body)
            self.assertEqual(failed.error, "protobuf parse failed")

    def test_duplicate_capture_filename_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            store = RawCaptureStore(directory)
            store.save(b"first", request_index=1, captured_at=NOW)
            with self.assertRaises(Exception):
                store.save(b"second", request_index=1, captured_at=NOW)


if __name__ == "__main__":
    unittest.main()
