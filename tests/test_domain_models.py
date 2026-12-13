from datetime import datetime, timezone
import unittest

from fr24_collector.core.models import (
    AcquisitionSource, Aircraft, Confidence, FieldValue, Flight,
    FlightStatus, TrackPoint,
)
from fr24_collector.core.identity import LinkResult, link_flight_to_aircraft
from fr24_collector.core.lifecycle import transition_flight


class DomainModelTests(unittest.TestCase):
    def test_icao24_normalized(self):
        self.assertEqual(Aircraft("a1b2c3").icao24, "A1B2C3")

    def test_invalid_icao24_rejected(self):
        with self.assertRaises(ValueError):
            Aircraft("not-an-address")

    def test_fr24_id_is_string_and_distinct(self):
        flight = Flight(1120075720)
        self.assertEqual(flight.fr24_id, "1120075720")
        self.assertIsNone(flight.aircraft_icao24)

    def test_field_metadata_requires_aware_time(self):
        with self.assertRaises(ValueError):
            FieldValue("ABC", observed_at=datetime(2026, 1, 1))

    def test_track_point_validates_coordinates(self):
        with self.assertRaises(ValueError):
            TrackPoint("123", datetime.now(timezone.utc), 91, 0, AcquisitionSource.LIVE_FEED)

    def test_matching_icao24_links(self):
        aircraft = Aircraft("A1B2C3")
        flight = Flight("42", aircraft_icao24="A1B2C3")
        decision = link_flight_to_aircraft(flight, aircraft)
        self.assertEqual(decision.result, LinkResult.LINKED)
        self.assertIn("42", aircraft.flight_ids)

    def test_mismatching_icao24_does_not_link(self):
        aircraft = Aircraft("A1B2C3")
        flight = Flight("42", aircraft_icao24="D4E5F6")
        decision = link_flight_to_aircraft(flight, aircraft)
        self.assertEqual(decision.result, LinkResult.CONFLICT)
        self.assertNotIn("42", aircraft.flight_ids)
        self.assertEqual(len(flight.conflicts), 1)

    def test_missing_icao24_does_not_link(self):
        aircraft = Aircraft("A1B2C3")
        flight = Flight("42")
        self.assertEqual(link_flight_to_aircraft(flight, aircraft).result, LinkResult.MISSING_ICAO24)

    def test_completion_requires_evidence(self):
        flight = Flight("42", status=FlightStatus.ACTIVE)
        with self.assertRaises(ValueError):
            transition_flight(flight, FlightStatus.COMPLETED)
        transition_flight(flight, FlightStatus.COMPLETED, explicit_completion=True)
        self.assertEqual(flight.status, FlightStatus.COMPLETED)


if __name__ == "__main__":
    unittest.main()
