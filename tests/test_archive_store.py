import json
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.json_store import (
    ArchiveError, append_jsonl, atomic_write_json, read_json, read_jsonl,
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

    def test_jsonl_incomplete_tail_is_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.jsonl"
            path.write_text('{"valid":true}\n{"broken":', encoding="utf-8")
            with self.assertRaises(ArchiveError):
                read_jsonl(path)


if __name__ == "__main__":
    unittest.main()
