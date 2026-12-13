import struct
import unittest

from protobuf_parser import encode_varint

from fr24_collector.decoder.livefeed import GrpcRpcError, decode_livefeed_body


def frame(flag, payload):
    return bytes([flag]) + len(payload).to_bytes(4, "big") + payload




def length_field(number, payload):
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def selected_flight(flight_id):
    return (
        encode_varint(1 << 3) + encode_varint(flight_id)
        + encode_varint((2 << 3) | 5) + struct.pack("<f", 51.5)
        + encode_varint((3 << 3) | 5) + struct.pack("<f", 42.25)
        + encode_varint(15 << 3) + encode_varint(1_700_000_000_000)
    )


class LiveFeedDecoderBridgeTests(unittest.TestCase):
    def test_valid_empty_response_decodes(self):
        body = frame(0, b"") + frame(0x80, b"grpc-status: 0\r\n")
        decoded = decode_livefeed_body(body, 12)
        self.assertEqual(decoded.request_index, 12)
        self.assertEqual(decoded.grpc_status, 0)
        self.assertEqual(decoded.feeds, ())

    def test_selected_flight_list_is_decoded_and_retained(self):
        response_payload = length_field(3, selected_flight(987654))
        trailer = b"grpc-status: 0" + bytes([13, 10])
        body = frame(0, response_payload) + frame(0x80, trailer)
        decoded = decode_livefeed_body(body, 42)
        self.assertEqual(len(decoded.selected_feeds), 1)
        self.assertEqual(decoded.selected_feeds[0].field_1, 987654)
        self.assertEqual(decoded.feeds[0].field_1, 987654)
        self.assertEqual(decoded.feeds[0].source.frame_index, 0)

    def test_rpc_error_raises(self):
        body = frame(0x80, b"grpc-status: 7\r\ngrpc-message: denied\r\n")
        with self.assertRaises(GrpcRpcError):
            decode_livefeed_body(body, 1)

    def test_missing_trailer_is_not_accepted(self):
        with self.assertRaises(GrpcRpcError):
            decode_livefeed_body(frame(0, b""), 1)

    def test_compressed_payload_is_explicitly_rejected(self):
        body = frame(1, b"opaque") + frame(0x80, b"grpc-status: 0\r\n")
        with self.assertRaises(ValueError):
            decode_livefeed_body(body, 1)


if __name__ == "__main__":
    unittest.main()
