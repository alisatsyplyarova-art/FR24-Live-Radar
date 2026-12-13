from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.repositories import AircraftRepository, FlightRepository, TrackRepository
from fr24_collector.core.models import AcquisitionSource, Aircraft, Confidence, FieldValue, Flight, TrackPoint


class RepositoryTests(unittest.TestCase):
    def test_aircraft_and_flight_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            aircraft_repo = AircraftRepository(directory)
            flight_repo = FlightRepository(directory)
            observed = datetime.now(timezone.utc)
            identity = FieldValue(
                "A1B2C3", source=AcquisitionSource.EXTRA_FLIGHT_INFO,
                confidence=Confidence.VERIFIED, observed_at=observed,
                updated_at=observed, raw_value=0xA1B2C3,
            )
            aircraft = Aircraft("a1b2c3", flight_ids={"100"}, icao24_metadata=identity)
            flight = Flight("100", aircraft_icao24="A1B2C3", aircraft_icao24_metadata=identity)
            aircraft_repo.save(aircraft)
            flight_repo.save(flight)
            loaded_aircraft = aircraft_repo.get("a1b2c3")
            loaded_flight = flight_repo.get("100")
            self.assertEqual(loaded_aircraft.flight_ids, {"100"})
            self.assertEqual(loaded_flight.aircraft_icao24, "A1B2C3")
            self.assertEqual(loaded_aircraft.icao24_metadata.confidence, Confidence.VERIFIED)
            self.assertEqual(loaded_flight.aircraft_icao24_metadata.raw_value, 0xA1B2C3)

    def test_track_deduplicates_identical_timestamp_and_position(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = TrackRepository(directory)
            point = TrackPoint("100", datetime.now(timezone.utc), 10, 20, AcquisitionSource.LIVE_FEED)
            self.assertTrue(repo.append(point))
            self.assertFalse(repo.append(point))
            self.assertEqual(len(repo.list("100")), 1)

    def test_track_append_recovers_torn_tail_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = TrackRepository(directory)
            timestamp = datetime.now(timezone.utc)
            first = TrackPoint("200", timestamp, 10, 20, AcquisitionSource.LIVE_FEED)
            self.assertTrue(repo.append(first))
            path = Path(directory) / "tracks" / "200.jsonl"
            with path.open("ab") as stream:
                stream.write(b'{"torn":')
            original = path.read_bytes()
            second = TrackPoint(
                "200", timestamp.replace(second=(timestamp.second + 1) % 60),
                10.1, 20.1, AcquisitionSource.LIVE_FEED,
            )
            self.assertTrue(repo.append(second))
            self.assertEqual(len(repo.list("200")), 2)
            backups = list((Path(directory) / "quarantine").glob("200.jsonl.*.original"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), original)

    def test_track_conflict_is_preserved_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = TrackRepository(directory)
            timestamp = datetime.now(timezone.utc)
            first = TrackPoint("100", timestamp, 10, 20, AcquisitionSource.LIVE_FEED)
            second = TrackPoint("100", timestamp, 11, 21, AcquisitionSource.FLIGHT_DETAILS_TRAIL)
            self.assertTrue(repo.append(first))
            self.assertFalse(repo.append(second))
            conflict_file = Path(directory) / "conflicts" / "track_100.jsonl"
            self.assertTrue(conflict_file.exists())
            self.assertEqual(len(repo.list("100")), 1)


if __name__ == "__main__":
    unittest.main()
