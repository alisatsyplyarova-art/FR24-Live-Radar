import struct
import unittest

from analysis_context import AnalysisContext
from feed_decoder import decode_feed
from fr24_collector.core.models import AcquisitionSource, Confidence
from fr24_collector.decoder.domain_adapter import adapt_livefeed_feed
from model import SourceRef
from protobuf_parser import encode_varint


def varint_field(number, value):
    return encode_varint(number << 3) + encode_varint(value & 0xFFFFFFFFFFFFFFFF)


def string_field(number, value):
    payload = value.encode("utf-8")
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def message_field(number, payload):
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def fixed32_field(number, value):
    return encode_varint((number << 3) | 5) + struct.pack("<f", value)


def feed_fixture(*, include_icao=True, latitude=51.5, longitude=-0.12):
    route = string_field(1, "LHR") + string_field(2, "JFK")
    extra = (
        string_field(1, "AB123")
        + string_field(2, "G-ABCD")
        + message_field(3, route)
        + string_field(4, "A320")
        + varint_field(5, 7700)
        + varint_field(6, -300)
    )
    if include_icao:
        extra += varint_field(14, 0x406B90)
    return (
        varint_field(1, 123456789)
        + fixed32_field(2, latitude)
        + fixed32_field(3, longitude)
        + varint_field(4, 270)
        + varint_field(5, 35000)
        + varint_field(6, 450)
        + varint_field(9, 1_700_000_000)
        + varint_field(10, 0)
        + string_field(11, "ABC123")
        + varint_field(12, 7)
        + message_field(13, extra)
        + varint_field(15, 1_700_000_000_000)
    )


class DomainAdapterTests(unittest.TestCase):
    def decode(self, payload):
        return decode_feed(
            payload,
            SourceRef(http_record_index=8, frame_index=2, protobuf_message_index=0),
            AnalysisContext(),
        )

    def test_creates_flight_aircraft_and_provenance_track(self):
        observation = adapt_livefeed_feed(self.decode(feed_fixture()), selected=True)
        flight = observation.flight
        aircraft = observation.aircraft

        self.assertEqual(flight.fr24_id, "123456789")
        self.assertEqual(flight.aircraft_icao24, "406B90")
        self.assertEqual(flight.aircraft_icao24_metadata.confidence, Confidence.VERIFIED)
        self.assertEqual(flight.aircraft_icao24_metadata.raw_value, 0x406B90)
        self.assertEqual(flight.callsign.value, "ABC123")
        self.assertEqual(flight.callsign.source, AcquisitionSource.LIVE_FEED)
        self.assertEqual(flight.callsign.confidence, Confidence.HIGH)
        self.assertEqual(flight.flight_number.value, "AB123")
        self.assertEqual(flight.registration.value, "G-ABCD")
        self.assertEqual(flight.origin.value, "LHR")
        self.assertEqual(flight.destination.value, "JFK")
        self.assertEqual(flight.vertical_speed_fpm.value, -300)
        self.assertEqual(flight.squawk.value, "7700")
        self.assertIs(flight.on_ground.value, False)
        self.assertEqual(aircraft.icao24, "406B90")
        self.assertEqual(aircraft.icao24_metadata.confidence, Confidence.VERIFIED)
        self.assertEqual(aircraft.flight_ids, {"123456789"})
        self.assertTrue(observation.selected)
        self.assertEqual(observation.fr24_data_source, 7)
        self.assertEqual(len(observation.track_points), 1)
        self.assertEqual(observation.track_points[0].source, AcquisitionSource.LIVE_FEED)

    def test_flight_without_icao_does_not_create_aircraft(self):
        observation = adapt_livefeed_feed(self.decode(feed_fixture(include_icao=False)))
        self.assertIsNone(observation.aircraft)
        self.assertIsNone(observation.flight.aircraft_icao24)
        self.assertTrue(any("ICAO24" in item for item in observation.diagnostics))

    def test_invalid_coordinates_are_not_promoted_to_domain_fields(self):
        observation = adapt_livefeed_feed(self.decode(feed_fixture(latitude=95, longitude=200)))
        self.assertIsNone(observation.flight.latitude)
        self.assertIsNone(observation.flight.longitude)
        self.assertIsNone(observation.flight.last_position_time)
        self.assertEqual(observation.track_points, ())

    def test_fr24_datasource_enum_is_not_used_as_acquisition_source(self):
        observation = adapt_livefeed_feed(self.decode(feed_fixture()))
        self.assertEqual(observation.flight.latitude.source, AcquisitionSource.LIVE_FEED)


if __name__ == "__main__":
    unittest.main()
