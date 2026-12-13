import json
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.metadata import rebuild_archive_metadata
from fr24_collector.archive.repositories import AircraftRepository, FlightRepository
from fr24_collector.core.models import Aircraft, FieldValue, Flight


class ArchiveMetadataTests(unittest.TestCase):
    def test_manifest_and_indexes_rebuild_from_files(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "archive"
            aircraft = Aircraft("A1B2C3", registration=FieldValue("N123AB"))
            flight = Flight("9001", aircraft_icao24="A1B2C3", callsign=FieldValue("ABC123"))
            AircraftRepository(archive).save(aircraft)
            FlightRepository(archive).save(flight)

            manifest = rebuild_archive_metadata(archive)
            self.assertEqual(manifest["file_count"], 2)
            self.assertTrue(all(item["integrity_status"] == "valid" for item in manifest["files"]))

            by_icao = json.loads((archive / "indexes" / "by_icao24.json").read_text(encoding="utf-8"))
            self.assertIn("a1b2c3", by_icao["entries"])
            by_call = json.loads((archive / "indexes" / "by_callsign.json").read_text(encoding="utf-8"))
            self.assertIn("abc123", by_call["entries"])

    def test_corrupt_file_is_reported_not_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "archive"
            folder = archive / "flights"
            folder.mkdir(parents=True)
            corrupt = folder / "bad.json"
            corrupt.write_text("{broken", encoding="utf-8")
            manifest = rebuild_archive_metadata(archive)
            self.assertTrue(corrupt.exists())
            self.assertEqual(manifest["files"][0]["integrity_status"], "invalid")


if __name__ == "__main__":
    unittest.main()
