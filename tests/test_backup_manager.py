import json
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.backup import BackupError, BackupManager


class BackupManagerTests(unittest.TestCase):
    def setup_manager(self, root, settings_path, har_path=None):
        return BackupManager(
            root=root,
            settings_path=settings_path,
            har_path=har_path,
        )

    def test_full_backup_verifies_and_excludes_har(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Collector"
            settings = root / "config" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text('{"schema_version":1}\n', encoding="utf-8")
            archive_file = root / "archive" / "flights" / "123.json"
            archive_file.parent.mkdir(parents=True)
            archive_file.write_text('{"fr24_id":"123"}\n', encoding="utf-8")
            capture = root / "captures" / "raw.bin"
            capture.parent.mkdir(parents=True)
            capture.write_bytes(b"raw-capture")
            log = root / "logs" / "collector.log"
            log.parent.mkdir(parents=True)
            log.write_text("safe log\n", encoding="utf-8")
            har = root / "archive" / "capture.har"
            har.write_text('{"cookies":"private"}', encoding="utf-8")
            (root / "archive" / ".env").write_text("secret", encoding="utf-8")

            manager = self.setup_manager(root, settings, har)
            result = manager.create_backup(categories=("settings", "archive", "captures", "logs"))
            verification = manager.verify_backup(result.path)
            self.assertTrue(verification.valid)
            self.assertEqual(verification.file_count, 4)
            manifest = json.loads((result.path / "manifest.json").read_text(encoding="utf-8"))
            paths = {item["path"] for item in manifest["files"]}
            self.assertIn("config/settings.json", paths)
            self.assertIn("archive/flights/123.json", paths)
            self.assertIn("captures/raw.bin", paths)
            self.assertIn("logs/collector.log", paths)
            self.assertNotIn("archive/capture.har", paths)
            self.assertNotIn("archive/.env", paths)
            self.assertEqual(manager.list_backups(), [result.path])

    def test_restore_creates_safety_backup_and_preserves_extra_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Collector"
            settings = root / "config" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text('{"value":"original"}', encoding="utf-8")
            data_file = root / "archive" / "flights" / "123.json"
            data_file.parent.mkdir(parents=True)
            data_file.write_text('{"value":"original"}', encoding="utf-8")
            manager = self.setup_manager(root, settings)
            backup = manager.create_backup(categories=("settings", "archive"))

            settings.write_text('{"value":"changed"}', encoding="utf-8")
            data_file.write_text('{"value":"changed"}', encoding="utf-8")
            extra = root / "archive" / "flights" / "999.json"
            extra.write_text('{"value":"extra"}', encoding="utf-8")

            result = manager.restore_backup(backup.path)
            self.assertEqual(result.errors, ())
            self.assertEqual(result.restored_files, 2)
            self.assertTrue(result.safety_backup.is_dir())
            self.assertEqual(settings.read_text(encoding="utf-8"), '{"value":"original"}')
            self.assertEqual(data_file.read_text(encoding="utf-8"), '{"value":"original"}')
            self.assertTrue(extra.is_file())

    def test_backup_snapshot_drains_archive_writer_queue(self):
        from fr24_collector.archive.repositories import (
            AircraftRepository, FlightRepository, TrackRepository,
        )
        from fr24_collector.archive.writer import ArchiveWriter
        from fr24_collector.core.models import Flight

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Collector"
            settings = root / "config" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text('{"schema_version":1}', encoding="utf-8")
            aircraft_repo = AircraftRepository(root / "archive")
            flight_repo = FlightRepository(root / "archive")
            track_repo = TrackRepository(root / "archive")
            writer = ArchiveWriter(aircraft_repo, flight_repo, track_repo)
            manager = BackupManager(
                root=root,
                settings_path=settings,
                archive_writer=writer,
                track_repository=track_repo,
            )
            try:
                future = writer.save_flight(Flight("321"))
                backup = manager.create_backup(categories=("settings", "archive"))
                self.assertTrue(future.done())
                self.assertTrue((backup.path / "archive" / "flights" / "321.json").is_file())
            finally:
                writer.close()

    def test_corrupt_backup_is_refused_for_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Collector"
            settings = root / "config" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text('{"value":1}', encoding="utf-8")
            manager = self.setup_manager(root, settings)
            backup = manager.create_backup(categories=("settings",))
            backup_file = backup.path / "config" / "settings.json"
            backup_file.write_text('{"value":2}', encoding="utf-8")
            verification = manager.verify_backup(backup.path)
            self.assertFalse(verification.valid)
            with self.assertRaises(BackupError):
                manager.restore_backup(backup.path)

    def test_manifest_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Collector"
            settings = root / "config" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text('{"value":1}', encoding="utf-8")
            manager = self.setup_manager(root, settings)
            backup = manager.create_backup(categories=("settings",))
            manifest_path = backup.path / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["files"][0]["path"] = "../outside.txt"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertFalse(manager.verify_backup(backup.path).valid)


if __name__ == "__main__":
    unittest.main()
