import json
from datetime import datetime, timezone
from urllib.request import urlopen
import unittest

from fr24_collector.api.server import CollectorApiServer
from fr24_collector.core.models import Aircraft, Flight


class Repository:
    def __init__(self, items):
        self.items = items

    def list_all(self):
        return list(self.items)

    def get_optional(self, identifier):
        return next((item for item in self.items if getattr(item, "fr24_id", getattr(item, "icao24", None)) == identifier), None)


class CollectorApiTests(unittest.TestCase):
    def test_health_and_archive_endpoints_return_json(self):
        flight = Flight(
            fr24_id="1120075720",
            callsign=None,
            last_seen=datetime.now(timezone.utc),
        )
        aircraft = Aircraft(icao24="71C535")
        server = CollectorApiServer(
            flight_repository=Repository([flight]),
            aircraft_repository=Repository([aircraft]),
            host="127.0.0.1",
            port=0,
            state_provider=lambda: "running",
        )
        server.start()
        base = f"http://127.0.0.1:{server.bound_port}"
        try:
            with urlopen(base + "/health", timeout=3) as response:
                health = json.loads(response.read().decode("utf-8"))
            self.assertTrue(health["ok"])
            self.assertEqual(health["api_version"], 1)

            with urlopen(base + "/api/v1/status", timeout=3) as response:
                status = json.loads(response.read().decode("utf-8"))
            self.assertEqual(status["collector_state"], "running")
            self.assertEqual(status["flight_count"], 1)
            self.assertEqual(status["aircraft_count"], 1)

            with urlopen(base + "/api/v1/flights", timeout=3) as response:
                flights = json.loads(response.read().decode("utf-8"))
            self.assertEqual(flights["count"], 1)
            self.assertEqual(flights["items"][0]["fr24_id"], "1120075720")
            self.assertEqual(flights["items"][0]["status"], "new")

            with urlopen(base + "/api/v1/flights/1120075720", timeout=3) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8"))["fr24_id"], "1120075720")
            with urlopen(base + "/api/v1/aircraft", timeout=3) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8"))["items"][0]["icao24"], "71C535")
            with urlopen(base + "/api/v1/aircraft/71C535", timeout=3) as response:
                self.assertEqual(json.loads(response.read().decode("utf-8"))["icao24"], "71C535")
        finally:
            server.close()
        self.assertFalse(server.running)

    def test_unknown_resource_returns_404_and_bad_identity_returns_400(self):
        server = CollectorApiServer(
            flight_repository=Repository([]),
            aircraft_repository=Repository([]),
            host="127.0.0.1",
            port=0,
        )
        server.start()
        base = f"http://127.0.0.1:{server.bound_port}"
        try:
            from urllib.error import HTTPError
            with self.assertRaises(HTTPError) as missing:
                urlopen(base + "/api/v1/flights/123", timeout=3)
            self.assertEqual(missing.exception.code, 404)
            with self.assertRaises(HTTPError) as invalid:
                urlopen(base + "/api/v1/aircraft/not-icao", timeout=3)
            self.assertEqual(invalid.exception.code, 400)
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
