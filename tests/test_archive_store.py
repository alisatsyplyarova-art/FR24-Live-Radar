import json
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.json_store import (
    ArchiveError, append_jsonl, atomic_write_json, read_json, read_jsonl, recover_jsonl_tail,
)


class ArchiveStoreTests(unittest.TestCase):
    def test_atomic_json_round_trip_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flight.json"
            atomic_write_json(path, {"version": 1})
            atomic_write_json(path, {"version": 2})
            self.assertEqual(read_json(path), {"version": 2})
            self.assertEqual(read_json(path.with_suffix(".json.bak")), {"version": 1})

    def test_jsonl_append_and_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.jsonl"
            append_jsonl(path, {"timestamp": "t1", "lat": 1.0})
            append_jsonl(path, {"timestamp": "t2", "lat": 2.0})
            self.assertEqual(len(read_jsonl(path)), 2)

    def test_recover_torn_tail_preserves_original_in_quarantine(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.jsonl"
            original = b'{"valid":true}\\n{"broken":'
            path.write_bytes(original)
            backup = recover_jsonl_tail(path)
            self.assertIsNotNone(backup)
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(read_jsonl(path), [{"valid": True}])

    def test_middle_corruption_is_never_truncated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.jsonl"
            original = b'{"first":1}\\n{broken}\\n{"last":3}'
            path.write_bytes(original)
            with self.assertRaises(ArchiveError):
                recover_jsonl_tail(path)
            self.assertEqual(path.read_bytes(), original)

    def test_valid_final_record_without_newline_is_completed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.jsonl"
            original = b'{"valid":true}'
            path.write_bytes(original)
            backup = recover_jsonl_tail(path)
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(read_jsonl(path), [{"valid": True}])

    def test_jsonl_incomplete_tail_is_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.jsonl"
            path.write_text('{"valid":true}\n{"broken":', encoding="utf-8")
            with self.assertRaises(ArchiveError):
                read_jsonl(path)


if __name__ == "__main__":
    unittest.main()
