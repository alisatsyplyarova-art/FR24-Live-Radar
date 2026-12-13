from concurrent.futures import TimeoutError
from pathlib import Path
import tempfile
import threading
import time
import unittest

from fr24_collector.archive.repositories import AircraftRepository, FlightRepository, TrackRepository
from fr24_collector.archive.writer import (
    ArchiveBackpressureError, ArchiveWriter, ArchiveWriterClosedError,
)
from fr24_collector.core.models import AcquisitionSource, Aircraft, Flight, TrackPoint


class ArchiveWriterTests(unittest.TestCase):
    def test_writer_persists_submitted_entities_and_flushes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            writer = ArchiveWriter(
                AircraftRepository(root), FlightRepository(root), TrackRepository(root),
            )
            aircraft_future = writer.save_aircraft(Aircraft("A1B2C3"))
            flight_future = writer.save_flight(Flight("9001", aircraft_icao24="A1B2C3"))
            point_future = writer.append_track(
                TrackPoint("9001", __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                           10, 20, AcquisitionSource.LIVE_FEED)
            )
            writer.flush(timeout=2)
            self.assertTrue(aircraft_future.result().exists())
            self.assertTrue(flight_future.result().exists())
            self.assertTrue(point_future.result())
            writer.close()
            with self.assertRaises(ArchiveWriterClosedError):
                writer.save_flight(Flight("9002"))

    def test_task_exception_is_reported_through_future(self):
        class BrokenRepository:
            def save(self, item):
                raise OSError("disk full")

        with tempfile.TemporaryDirectory() as directory:
            writer = ArchiveWriter(BrokenRepository(), FlightRepository(directory), TrackRepository(directory))
            future = writer.save_aircraft(Aircraft("A1B2C3"))
            with self.assertRaisesRegex(OSError, "disk full"):
                future.result(timeout=2)
            writer.close()

    def test_full_queue_applies_explicit_backpressure(self):
        entered = threading.Event()
        release = threading.Event()

        class SlowRepository:
            def save(self, item):
                entered.set()
                release.wait(2)
                return item

        with tempfile.TemporaryDirectory() as directory:
            writer = ArchiveWriter(SlowRepository(), FlightRepository(directory), TrackRepository(directory),
                                   max_queue_size=1)
            first = writer.save_aircraft(Aircraft("A1B2C3"))
            self.assertTrue(entered.wait(2))
            second = writer.save_aircraft(Aircraft("B1B2C3"))
            with self.assertRaises(ArchiveBackpressureError):
                writer.save_aircraft(Aircraft("C1B2C3"))
            release.set()
            self.assertEqual(first.result(timeout=2).icao24, "A1B2C3")
            self.assertEqual(second.result(timeout=2).icao24, "B1B2C3")
            writer.close(timeout=2)


if __name__ == "__main__":
    unittest.main()
