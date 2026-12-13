from types import SimpleNamespace
import unittest

from fr24_collector.services.analysis import build_analysis_snapshot


def field(value):
    return SimpleNamespace(value=value)


class FakeRepository:
    def __init__(self, items):
        self.items = items

    def list_all(self):
        return list(self.items)


class FakeTrackRepository:
    def __init__(self, tracks):
        self.tracks = tracks

    def list(self, fr24_id):
        return list(self.tracks.get(fr24_id, []))


class AnalysisServiceTests(unittest.TestCase):
    def test_builds_local_archive_counts_and_aggregates(self):
        flights = [
            SimpleNamespace(
                fr24_id="100", status=field("active"), aircraft_icao24="ABC123",
                registration=field("N123AB"), aircraft_type=field("A320"),
                origin=field("JFK"), destination=field("LHR"),
            ),
            SimpleNamespace(
                fr24_id="200", status=field("completed"), aircraft_icao24=None,
                registration=None, aircraft_type=None,
                origin=field("JFK"), destination=field("BOS"),
            ),
        ]
        tracks = {
            "100": [
                SimpleNamespace(source=field("livefeed"), altitude_ft=30000, ground_speed_kt=420.0),
                SimpleNamespace(source=field("position_buffer"), altitude_ft=32000, ground_speed_kt=440.0),
            ],
            "200": [
                SimpleNamespace(source=field("livefeed"), altitude_ft=None, ground_speed_kt=None),
            ],
        }
        snapshot = build_analysis_snapshot(
            FakeRepository(flights),
            FakeRepository([object(), object(), object()]),
            FakeTrackRepository(tracks),
        )
        self.assertEqual(snapshot.flight_count, 2)
        self.assertEqual(snapshot.aircraft_count, 3)
        self.assertEqual(snapshot.track_point_count, 3)
        self.assertEqual(snapshot.active_flight_count, 1)
        self.assertEqual(snapshot.completed_flight_count, 1)
        self.assertEqual(snapshot.flights_with_icao24, 1)
        self.assertEqual(snapshot.flights_with_registration, 1)
        self.assertEqual(snapshot.flights_with_aircraft_type, 1)
        self.assertEqual(snapshot.flights_with_route, 2)
        self.assertEqual(snapshot.average_altitude_ft, 31000.0)
        self.assertEqual(snapshot.average_ground_speed_kt, 430.0)
        self.assertEqual(snapshot.track_sources, (("livefeed", 2), ("position_buffer", 1)))
        self.assertEqual(snapshot.origins, (("JFK", 2),))
        self.assertEqual(snapshot.routes, (("JFK → BOS", 1), ("JFK → LHR", 1)))

    def test_empty_archive_returns_empty_safe_metrics(self):
        snapshot = build_analysis_snapshot(
            FakeRepository([]), FakeRepository([]), FakeTrackRepository({}),
        )
        self.assertEqual(snapshot.flight_count, 0)
        self.assertEqual(snapshot.track_point_count, 0)
        self.assertIsNone(snapshot.average_altitude_ft)
        self.assertIsNone(snapshot.average_ground_speed_kt)
        self.assertEqual(snapshot.statuses, ())


if __name__ == "__main__":
    unittest.main()
