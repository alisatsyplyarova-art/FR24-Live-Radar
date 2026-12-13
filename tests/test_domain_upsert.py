from datetime import datetime, timezone
import unittest

from fr24_collector.core.models import (
    AcquisitionSource, Aircraft, Confidence, FieldValue, Flight, FlightStatus,
)
from fr24_collector.core.upsert import merge_aircraft, merge_flight


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def fv(value, source):
    return FieldValue(
        value, source=source, confidence=Confidence.HIGH,
        observed_at=NOW, updated_at=NOW,
    )


class DomainUpsertTests(unittest.TestCase):
    def test_livefeed_telemetry_wins_over_stale_flightdetails(self):
        current = Flight(
            "100",
            latitude=fv(50.0, AcquisitionSource.LIVE_FEED),
            registration=fv("OLD", AcquisitionSource.EXTRA_FLIGHT_INFO),
            status=FlightStatus.ACTIVE,
        )
        incoming = Flight(
            "100",
            latitude=fv(51.0, AcquisitionSource.FLIGHT_DETAILS),
            registration=fv("NEW", AcquisitionSource.FLIGHT_DETAILS),
            status=FlightStatus.ACTIVE,
        )
        merged = merge_flight(current, incoming)
        self.assertEqual(merged.latitude.value, 50.0)
        self.assertEqual(merged.registration.value, "NEW")
        self.assertEqual(len(merged.conflicts), 2)

    def test_icao_identity_conflict_does_not_replace_existing_link(self):
        current = Flight("100", aircraft_icao24="A1B2C3")
        incoming = Flight("100", aircraft_icao24="B1C2D3")
        merged = merge_flight(current, incoming)
        self.assertEqual(merged.aircraft_icao24, "A1B2C3")
        self.assertTrue(any(item["type"] == "icao24_identity_conflict" for item in merged.conflicts))

    def test_completed_flight_is_not_reactivated(self):
        current = Flight("100", status=FlightStatus.COMPLETED)
        incoming = Flight("100", status=FlightStatus.ACTIVE)
        self.assertEqual(merge_flight(current, incoming).status, FlightStatus.COMPLETED)

    def test_aircraft_merge_requires_same_icao_and_unions_flights(self):
        current = Aircraft("A1B2C3", flight_ids={"1"})
        incoming = Aircraft("A1B2C3", flight_ids={"2"})
        merged = merge_aircraft(current, incoming)
        self.assertEqual(merged.flight_ids, {"1", "2"})
        with self.assertRaises(ValueError):
            merge_aircraft(current, Aircraft("B1C2D3"))


if __name__ == "__main__":
    unittest.main()
