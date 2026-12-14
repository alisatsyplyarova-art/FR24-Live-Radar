import json
from pathlib import Path
import tempfile
import unittest

from fr24_collector.airports import bundled_airports, load_airports


class AirportCatalogTests(unittest.TestCase):
    def test_bundled_catalog_contains_major_world_airports_and_russia(self):
        airports = bundled_airports()
        codes = {item["icao"] for item in airports}
        self.assertIn("EGLL", codes)
        self.assertIn("UUEE", codes)
        self.assertIn("UBBB", codes)

    def test_cached_russian_airports_are_loaded_with_world_hubs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "airports.json"
            cached = [{
                "icao": "UWWW", "iata": "KUF", "name": "Kurumoch",
                "municipality": "Samara", "country": "Russia",
                "latitude": 53.5, "longitude": 50.1, "type": "large_airport",
            }]
            path.write_text(json.dumps(cached), encoding="utf-8")
            airports = load_airports(path)
            self.assertTrue(any(item.get("icao") == "EGLL" for item in airports))
            self.assertTrue(any(item.get("icao") == "UWWW" for item in airports))

    def test_airports_are_sorted_by_city_then_name_case_insensitively(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "airports.json"
            cached = [
                {"icao": "ZZZZ", "iata": "ZZZ", "name": "Zulu Airport", "municipality": "Baku", "country": "Azerbaijan", "latitude": 40.0, "longitude": 50.0},
                {"icao": "YYYY", "iata": "YYY", "name": "Alpha Airport", "municipality": "Baku", "country": "Azerbaijan", "latitude": 40.1, "longitude": 50.1},
                {"icao": "XXXX", "iata": "XXX", "name": "Middle Airport", "municipality": "Aachen", "country": "Germany", "latitude": 50.0, "longitude": 6.0},
            ]
            path.write_text(json.dumps(cached), encoding="utf-8")
            airports = load_airports(path)
            positions = {item["icao"]: index for index, item in enumerate(airports)}
            self.assertLess(positions["XXXX"], positions["YYYY"])
            self.assertLess(positions["YYYY"], positions["ZZZZ"])

    def test_missing_cache_returns_world_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            airports = load_airports(Path(directory) / "missing.json")
            self.assertGreaterEqual(len(airports), 30)


if __name__ == "__main__":
    unittest.main()
