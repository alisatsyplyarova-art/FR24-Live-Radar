import json
from datetime import datetime, timezone
from urllib.request import urlopen
import unittest

from fr24_collector.api.server import CollectorApiServer
from fr24_collector.core.models import Aircraft, Flight, FieldValue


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
            self.assertEqual(health["status"], "ok")
            self.assertEqual(health["aircraft"], 0)
            self.assertIsInstance(health["now"], int)

            with urlopen(base + "/aircraft", timeout=3) as response:
                snapshot = json.loads(response.read().decode("utf-8"))
            self.assertEqual(snapshot["count"], 0)
            self.assertEqual(snapshot["aircraft"], [])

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

    def test_esp32_compatible_v2_route_filters_nearby_aircraft(self):
        now = datetime.now(timezone.utc)
        flight = Flight(
            fr24_id="1120075720",
            aircraft_icao24="71C535",
            callsign=FieldValue("KAL053", observed_at=now, updated_at=now),
            flight_number=FieldValue("KE053", observed_at=now, updated_at=now),
            latitude=FieldValue(54.91, observed_at=now, updated_at=now),
            longitude=FieldValue(82.33, observed_at=now, updated_at=now),
            altitude_ft=FieldValue(32000, observed_at=now, updated_at=now),
            ground_speed_kt=FieldValue(450.0, observed_at=now, updated_at=now),
            track_deg=FieldValue(270.0, observed_at=now, updated_at=now),
            on_ground=FieldValue(False, observed_at=now, updated_at=now),
            last_seen=now,
            last_position_time=now,
        )
        requested_areas = []
        server = CollectorApiServer(
            flight_repository=Repository([flight]),
            aircraft_repository=Repository([Aircraft(icao24="71C535")]),
            host="127.0.0.1",
            port=0,
            area_request_callback=lambda lat, lon, radius: requested_areas.append((lat, lon, radius)),
        )
        server.start()
        base = f"http://127.0.0.1:{server.bound_port}"
        try:
            with urlopen(base + "/v2/lat/54.91/lon/82.33/dist/50", timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(set(payload), {"ac", "msg", "now", "total", "ctime", "ptime"})
            self.assertEqual(payload["msg"], "No error")
            self.assertEqual(payload["total"], 1)
            self.assertEqual(payload["ac"][0]["fr24_id"], "1120075720")
            self.assertEqual(payload["ac"][0]["flight"], "KAL053")
            self.assertEqual(payload["ac"][0]["flight_number"], "KE053")
            self.assertEqual(payload["ac"][0]["hex"], "71C535")
            self.assertEqual(payload["ac"][0]["altitude_ft"], 32000)
            self.assertEqual(payload["ac"][0]["speed_kt"], 450.0)
            self.assertIs(payload["ac"][0]["on_ground"], False)
            self.assertEqual(requested_areas, [(54.91, 82.33, 50.0)])
        finally:
            server.close()

    def test_v2_excludes_old_position_even_when_flight_was_recently_seen(self):
        now = datetime.now(timezone.utc)
        fresh = Flight(
            fr24_id="FRESH01",
            latitude=FieldValue(54.91, observed_at=now, updated_at=now),
            longitude=FieldValue(82.33, observed_at=now, updated_at=now),
            last_seen=now,
            last_position_time=now,
        )
        stale = Flight(
            fr24_id="STALE01",
            latitude=FieldValue(54.92, observed_at=now, updated_at=now),
            longitude=FieldValue(82.34, observed_at=now, updated_at=now),
            last_seen=now,
            last_position_time=now - __import__("datetime").timedelta(minutes=5),
        )
        server = CollectorApiServer(
            flight_repository=Repository([fresh, stale]),
            aircraft_repository=Repository([]),
            host="127.0.0.1",
            port=0,
        )
        server.start()
        try:
            with urlopen(f"http://127.0.0.1:{server.bound_port}/v2/lat/54.91/lon/82.33/dist/50", timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["total"], 1)
            self.assertEqual(payload["ac"][0]["fr24_id"], "FRESH01")
        finally:
            server.close()

    def test_v2_route_rejects_radius_above_standard_limit(self):
        server = CollectorApiServer(
            flight_repository=Repository([]),
            aircraft_repository=Repository([]),
            host="127.0.0.1",
            port=0,
        )
        server.start()
        try:
            from urllib.error import HTTPError
            with self.assertRaises(HTTPError) as invalid:
                urlopen(f"http://127.0.0.1:{server.bound_port}/v2/lat/0/lon/0/dist/501", timeout=3)
            self.assertEqual(invalid.exception.code, 400)
        finally:
            server.close()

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
