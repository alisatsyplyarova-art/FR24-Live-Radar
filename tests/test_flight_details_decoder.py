import struct
import unittest

from fr24_collector.decoder.flight_details import (
    FlightDetailsDataStatus, FlightDetailsError, FlightDetailsProtocolError,
    FlightNotFoundError, build_flight_details_request, decode_flight_details_response,
)
from protobuf_parser import collect_fields, encode_varint, iter_fields


def varint_field(number, value):
    return encode_varint(number << 3) + encode_varint(value & 0xFFFFFFFFFFFFFFFF)


def string_field(number, value):
    data = value.encode("utf-8")
    return encode_varint((number << 3) | 2) + encode_varint(len(data)) + data


def message_field(number, data):
    return encode_varint((number << 3) | 2) + encode_varint(len(data)) + data


def fixed32_field(number, value):
    return encode_varint((number << 3) | 5) + struct.pack("<f", value)


def fixed64_field(number, value):
    return encode_varint((number << 3) | 1) + struct.pack("<d", value)


def grpc_body(payload, status=0):
    trailer = b"grpc-status: " + str(status).encode("ascii") + bytes([13, 10])
    return (
        bytes([0]) + len(payload).to_bytes(4, "big") + payload
        + bytes([0x80]) + len(trailer).to_bytes(4, "big") + trailer
    )


def details_payload(icao=0x71C535):
    aircraft = (
        varint_field(1, icao)
        + string_field(2, "B-HUJ")
        + varint_field(3, 3)
        + string_field(4, "B744")
        + string_field(6, "Boeing 747-400")
    )
    image = string_field(1, "https://example.invalid/photo.jpg") + string_field(3, "https://example.invalid/thumb.jpg")
    aircraft += message_field(11, image)

    schedule = string_field(1, "CX8747") + varint_field(7, 1_700_000_000)
    progress = varint_field(1, 100000) + varint_field(2, 20000) + varint_field(10, 82)
    flight_info = (
        varint_field(1, 123456789)
        + fixed32_field(2, 51.5)
        + fixed32_field(3, -0.12)
        + varint_field(4, 270)
        + varint_field(5, 35000)
        + varint_field(6, 450)
        + varint_field(8, 1_700_000_000_000)
        + varint_field(9, 0)
        + string_field(10, "CX8747")
        + varint_field(15, 7500)
        + varint_field(17, -300)
        + string_field(19, "Shannon UIR")
    )
    point = varint_field(1, 5123456) + varint_field(2, -12345)
    flight_plan = (
        string_field(1, "VHHH")
        + string_field(2, "KJFK")
        + string_field(3, "CX8747")
        + fixed64_field(4, 1234.5)
        + message_field(7, point)
    )
    trail = (
        varint_field(1, 1_700_000_000)
        + fixed32_field(2, 51.5)
        + fixed32_field(3, -0.12)
        + varint_field(4, 35000)
        + varint_field(5, 450)
        + varint_field(6, 270)
        + varint_field(7, -300)
        + varint_field(8, 4)
    )
    recent = varint_field(1, -100) + varint_field(2, 200) + varint_field(3, 1000)
    position_buffer = message_field(1, recent)
    return (
        message_field(1, aircraft)
        + message_field(2, schedule)
        + message_field(3, progress)
        + message_field(4, flight_info)
        + message_field(5, flight_plan)
        + message_field(6, trail)
        + message_field(7, position_buffer)
    )


class FlightDetailsDecoderTests(unittest.TestCase):
    def test_builds_fixed32_flight_id_request(self):
        body = build_flight_details_request(0x12345678)
        self.assertEqual(body[0], 0)
        payload = body[5:]
        fields = collect_fields(payload)
        self.assertEqual(fields[1][0].raw_value, struct.pack("<I", 0x12345678))
        self.assertEqual(int(fields[2][0].value), 0)
        self.assertEqual(int(fields[3][0].value), 1)

    def test_request_validation(self):
        with self.assertRaises(FlightDetailsError):
            build_flight_details_request(True)
        with self.assertRaises(FlightDetailsError):
            build_flight_details_request(1.0)
        with self.assertRaises(FlightDetailsError):
            build_flight_details_request(1, restriction_mode=1.0)

    def test_decodes_complete_flight_details_response(self):
        result = decode_flight_details_response(grpc_body(details_payload()), 123456789)
        self.assertEqual(result.data_status, FlightDetailsDataStatus.COMPLETE)
        self.assertEqual(result.icao_hex, "71C535")
        self.assertEqual(result.aircraft_info["registration"], "B-HUJ")
        self.assertEqual(result.aircraft_info["aircraft_type"], "B744")
        self.assertEqual(len(result.aircraft_info["images"]), 1)
        self.assertEqual(result.schedule_info["flight_number"], "CX8747")
        self.assertEqual(result.flight_progress["progress_pct"], 82)
        self.assertEqual(result.flight_info["vertical_speed_fpm"], -300)
        self.assertEqual(result.flight_info["callsign"], "CX8747")
        self.assertEqual(result.flight_plan["departure"], "VHHH")
        self.assertEqual(result.flight_plan["destination"], "KJFK")
        self.assertAlmostEqual(result.flight_plan["length"], 1234.5)
        self.assertEqual(len(result.flight_plan["waypoints"]), 1)
        self.assertEqual(len(result.flight_trail_list), 1)
        self.assertEqual(result.flight_trail_list[0]["altitude_ft"], 35000)
        self.assertEqual(result.position_buffer[0]["delta_lat"], -100)

    def test_response_flight_id_must_match_requested_id(self):
        with self.assertRaises(FlightDetailsProtocolError):
            decode_flight_details_response(grpc_body(details_payload()), 987654321)

    def test_zero_icao_returns_partial_result(self):
        result = decode_flight_details_response(grpc_body(details_payload(icao=0)), 123456789)
        self.assertEqual(result.data_status, FlightDetailsDataStatus.PARTIAL)
        self.assertIsNone(result.icao_address)

    def test_not_found_status_is_distinct(self):
        with self.assertRaises(FlightNotFoundError):
            decode_flight_details_response(grpc_body(b"", status=5), 123456789)

    def test_missing_trailer_is_rejected(self):
        payload = details_payload()
        body = bytes([0]) + len(payload).to_bytes(4, "big") + payload
        with self.assertRaises(FlightDetailsProtocolError):
            decode_flight_details_response(body, 123456789)

    def test_invalid_nonzero_icao_is_rejected(self):
        with self.assertRaises(FlightDetailsProtocolError):
            decode_flight_details_response(grpc_body(details_payload(icao=0x1000000)), 123456789)


if __name__ == "__main__":
    unittest.main()
