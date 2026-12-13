from datetime import datetime, timezone
import unittest

from fr24_collector.core.models import (
    AcquisitionSource, Confidence, FieldValue, Flight,
)
from fr24_collector.decoder.flight_details import (
    FlightDetailsDataStatus, FlightDetailsResult,
)
from fr24_collector.decoder.flight_details_adapter import apply_flight_details


OBSERVED = datetime(2026, 12, 13, tzinfo=timezone.utc)


def field(value, source=AcquisitionSource.LIVE_FEED, confidence=Confidence.HIGH):
    return FieldValue(value, source=source, confidence=confidence, observed_at=OBSERVED, updated_at=OBSERVED)


def result(icao=0x71C535):
    return FlightDetailsResult(
        flight_id=123,
        icao_address=icao,
        icao_hex=f"{icao:06X}" if icao else None,
        data_status=FlightDetailsDataStatus.COMPLETE if icao else FlightDetailsDataStatus.PARTIAL,
        aircraft_info={
            "icao_address": icao,
            "registration": "N123AB",
            "aircraft_type": "A320",
            "full_description": "Airbus A320-214",
            "country_of_reg": 3,
            "images": ({"url": "https://example.invalid/a.jpg", "copyright": "Photographer"},),
        },
        schedule_info={"flight_number": "AB123"},
        flight_progress={"progress_pct": 77},
        flight_info={
            "timestamp_ms": 1_700_000_000_000,
            "server_time_ms": 1_700_000_000_500,
            "callsign": "ABC123",
            "latitude": 52.0,
            "longitude": 1.0,
            "altitude_ft": 36000,
            "ground_speed_kt": 440,
            "track_deg": 270,
            "vertical_speed_fpm": -250,
            "squawk": 7500,
            "on_ground": False,
        },
        flight_plan={"departure": "EGLL", "destination": "KJFK"},
        flight_trail_list=(
            {
                "timestamp": 1_700_000_000,
                "latitude": 51.5,
                "longitude": -0.1,
                "altitude_ft": 35000,
                "ground_speed_kt": 430,
                "track_deg": 260,
                "vertical_speed_fpm": -100,
            },
        ),
        position_buffer=(
            {"delta_lat": 100, "delta_lon": -200, "delta_ms": 1000},
        ),
        raw_payload_hex="",
    )


class FlightDetailsAdapterTests(unittest.TestCase):
    def test_merges_enrichment_and_links_verified_aircraft(self):
        flight = Flight(
            "123",
            callsign=field("ABC123"),
            latitude=field(51.0),
            registration=field("OLD123", AcquisitionSource.EXTRA_FLIGHT_INFO),
        )
        observation = apply_flight_details(flight, None, result())
        self.assertEqual(flight.flight_number.value, "AB123")
        self.assertEqual(flight.registration.value, "N123AB")
        self.assertEqual(flight.origin.value, "EGLL")
        self.assertEqual(flight.destination.value, "KJFK")
        self.assertEqual(flight.latitude.value, 51.0)
        self.assertEqual(flight.latitude.source, AcquisitionSource.LIVE_FEED)
        self.assertTrue(flight.conflicts)
        self.assertEqual(observation.aircraft.icao24, "71C535")
        self.assertEqual(observation.aircraft.flight_ids, {"123"})
        self.assertEqual(observation.aircraft.icao24_metadata.confidence, Confidence.VERIFIED)
        self.assertEqual(observation.aircraft.description.value, "Airbus A320-214")
        self.assertEqual(len(observation.aircraft.image_records), 1)
        self.assertTrue(observation.identity_linked)
        self.assertEqual(len(observation.track_points), 2)

    def test_icao_conflict_never_overwrites_existing_flight_identity(self):
        flight = Flight("123", aircraft_icao24="A1B2C3")
        observation = apply_flight_details(flight, None, result())
        self.assertEqual(flight.aircraft_icao24, "A1B2C3")
        self.assertIsNone(observation.aircraft)
        self.assertFalse(observation.identity_linked)
        self.assertTrue(any(item["type"] == "flight_details_icao24_conflict" for item in flight.conflicts))

    def test_flight_id_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            apply_flight_details(Flight("999"), None, result())

    def test_partial_details_do_not_create_aircraft(self):
        observation = apply_flight_details(Flight("123"), None, result(icao=0))
        self.assertIsNone(observation.aircraft)
        self.assertIsNone(observation.flight.aircraft_icao24)


if __name__ == "__main__":
    unittest.main()
