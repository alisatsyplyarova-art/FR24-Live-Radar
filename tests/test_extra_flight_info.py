import unittest

from feed_decoder import decode_feed
from analysis_context import AnalysisContext
from fr24_collector.decoder.extra_flight_info import (
    parse_extra_flight_info, parse_feed_extra_flight_info,
)
from model import SourceRef
from protobuf_parser import encode_varint


def varint_field(number, value):
    return encode_varint(number << 3) + encode_varint(value & 0xFFFFFFFFFFFFFFFF)


def string_field(number, value):
    payload = value.encode("utf-8")
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def message_field(number, payload):
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


class ExtraFlightInfoTests(unittest.TestCase):
    def fixture(self, icao=0x71C535):
        route = string_field(1, "HKG") + string_field(2, "JFK") + string_field(3, "BOS")
        schedule = varint_field(5, 1_700_000_000) + varint_field(7, 82)
        ems = varint_field(5, 245) + varint_field(7, 704)
        availability = varint_field(5, 1) + varint_field(7, 0)
        return (
            string_field(1, "CX8747")
            + string_field(2, "B-HUJ")
            + message_field(3, route)
            + string_field(4, "B744")
            + varint_field(5, 7500)
            + varint_field(6, -500)
            + string_field(7, "17 years")
            + varint_field(8, 3)
            + message_field(9, schedule)
            + varint_field(10, 12)
            + varint_field(11, 42)
            + message_field(12, ems)
            + message_field(13, availability)
            + varint_field(14, icao)
            + varint_field(15, 60)
            + varint_field(16, 0)
            + varint_field(17, 1)
            + varint_field(18, 1)
            + string_field(19, "ZNY")
        )

    def test_parses_verified_identity_and_flight_metadata(self):
        info = parse_extra_flight_info(self.fixture())
        self.assertEqual(info.flight_number, "CX8747")
        self.assertEqual(info.registration, "B-HUJ")
        self.assertEqual(info.route.origin, "HKG")
        self.assertEqual(info.route.destination, "JFK")
        self.assertEqual(info.route.diverted_to, "BOS")
        self.assertEqual(info.aircraft_type, "B744")
        self.assertEqual(info.squawk, 7500)
        self.assertEqual(info.vertical_speed_fpm, -500)
        self.assertEqual(info.icao_address, 0x71C535)
        self.assertEqual(info.icao_hex, "71C535")
        self.assertEqual(info.operated_by_id, 60)
        self.assertFalse(info.squawk_availability)
        self.assertTrue(info.vspeed_availability)
        self.assertEqual(info.schedule["progress_pct"], 82)
        self.assertEqual(info.ems_info["mach"], 704)
        self.assertTrue(info.ems_availability["ias"])
        self.assertFalse(info.ems_availability["mach"])

    def test_present_zero_is_not_treated_as_missing(self):
        info = parse_extra_flight_info(varint_field(16, 0) + varint_field(14, 0))
        self.assertIs(info.squawk_availability, False)
        self.assertIsNone(info.icao_address)
        self.assertTrue(info.validation_errors)

    def test_adapter_reads_extra_info_from_legacy_feed(self):
        feed_bytes = (
            varint_field(1, 12345)
            + message_field(13, self.fixture())
        )
        feed = decode_feed(
            feed_bytes,
            SourceRef(http_record_index=1, frame_index=2, protobuf_message_index=0),
            AnalysisContext(),
        )
        info = parse_feed_extra_flight_info(feed)
        self.assertEqual(info.icao_hex, "71C535")


if __name__ == "__main__":
    unittest.main()
