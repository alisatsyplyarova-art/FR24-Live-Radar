from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.json_store import ArchiveError, atomic_replace_bytes


class AtomicReplaceBytesTests(unittest.TestCase):
    def test_replacement_preserves_and_verifies_original_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "track.jsonl"
            backup = root / "backups" / "track.jsonl"
            original = b'{"timestamp":"2020-01-01T00:00:00+00:00"}\n'
            target.write_bytes(original)
            returned = atomic_replace_bytes(target, b"", backup_path=backup)
            self.assertEqual(target.read_bytes(), b"")
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(returned, backup)

    def test_existing_backup_path_prevents_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "track.jsonl"
            backup = root / "backup.jsonl"
            target.write_bytes(b"original")
            backup.write_bytes(b"previous-backup")
            with self.assertRaises(ArchiveError):
                atomic_replace_bytes(target, b"replacement", backup_path=backup)
            self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(backup.read_bytes(), b"previous-backup")


if __name__ == "__main__":
    unittest.main()
