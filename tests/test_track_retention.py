from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.repositories import FlightRepository, TrackRepository
from fr24_collector.archive.retention import TrackRetentionManager, TrackRetentionPolicy
from fr24_collector.core.models import (
    AcquisitionSource, Confidence, Flight, FlightStatus, TrackPoint,
)


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def point(fr24_id, days_ago, lat):
    return TrackPoint(
        fr24_id=fr24_id,
        timestamp=NOW - timedelta(days=days_ago),
        latitude=lat,
        longitude=50.0,
        source=AcquisitionSource.LIVE_FEED,
        confidence=Confidence.HIGH,
    )


class TrackRetentionTests(unittest.TestCase):
    def setup_manager(self, root, policy):
        flight_repo = FlightRepository(root)
        track_repo = TrackRepository(root)
        return TrackRetentionManager(
            track_repository=track_repo,
            flight_repository=flight_repo,
            root=root,
            policy=policy,
        ), flight_repo, track_repo

    def test_preview_and_apply_remove_old_tracks_but_protect_active_flights(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager, flights, tracks = self.setup_manager(
                root, TrackRetentionPolicy(max_age_days=30, max_size_bytes=None),
            )
            flights.save(Flight("100", status=FlightStatus.ACTIVE))
            flights.save(Flight("200", status=FlightStatus.COMPLETED))
            tracks.append(point("100", 100, 40.0))
            tracks.append(point("100", 1, 40.1))
            tracks.append(point("200", 100, 41.0))
            tracks.append(point("200", 1, 41.1))

            preview = manager.preview(now=NOW)
            self.assertEqual(preview.records_removed, 1)
            self.assertEqual(preview.protected_flights, 1)
            self.assertEqual(len(tracks.list("100")), 2)
            self.assertEqual(len(tracks.list("200")), 2)

            result = manager.apply(now=NOW)
            self.assertEqual(result.errors, ())
            self.assertEqual(len(result.backup_paths), 1)
            self.assertEqual(len(tracks.list("100")), 2)
            self.assertEqual(len(tracks.list("200")), 1)
            self.assertTrue(result.backup_paths[0].is_file())
            self.assertTrue((root / "flights" / "100.json").is_file())
            self.assertTrue((root / "flights" / "200.json").is_file())

    def test_max_size_removes_oldest_eligible_points_first(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager, flights, tracks = self.setup_manager(
                root, TrackRetentionPolicy(max_age_days=None, max_size_bytes=1),
            )
            flights.save(Flight("100", status=FlightStatus.COMPLETED))
            tracks.append(point("100", 10, 40.0))
            tracks.append(point("100", 5, 40.1))
            preview = manager.preview(now=NOW)
            self.assertEqual(preview.records_removed, 2)
            self.assertEqual(preview.total_after_bytes, 0)
            result = manager.apply(now=NOW)
            self.assertEqual(result.errors, ())
            self.assertEqual(tracks.list("100"), [])

    def test_corrupt_or_incomplete_track_files_are_never_rewritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager, flights, tracks = self.setup_manager(
                root, TrackRetentionPolicy(max_age_days=1, max_size_bytes=None),
            )
            flights.save(Flight("100", status=FlightStatus.COMPLETED))
            tracks.directory.mkdir(parents=True)
            corrupt = tracks.directory / "100.jsonl"
            original = b'{"timestamp":"bad"}\nnot-json\n'
            corrupt.write_bytes(original)
            incomplete = tracks.directory / "200.jsonl"
            incomplete_original = b'{"timestamp":"2020-01-01T00:00:00+00:00"}'
            incomplete.write_bytes(incomplete_original)
            result = manager.apply(now=NOW)
            self.assertEqual(corrupt.read_bytes(), original)
            self.assertEqual(incomplete.read_bytes(), incomplete_original)
            self.assertIn("100.jsonl", result.preview.skipped_files)
            self.assertIn("200.jsonl", result.preview.skipped_files)
            self.assertEqual(result.backup_paths, ())

    def test_unlimited_age_without_size_limit_removes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager, flights, tracks = self.setup_manager(
                root, TrackRetentionPolicy(max_age_days=None, max_size_bytes=None),
            )
            flights.save(Flight("100", status=FlightStatus.COMPLETED))
            tracks.append(point("100", 1000, 40.0))
            preview = manager.preview(now=NOW)
            self.assertEqual(preview.records_removed, 0)
            self.assertEqual(preview.files_to_rewrite, 0)


if __name__ == "__main__":
    unittest.main()
