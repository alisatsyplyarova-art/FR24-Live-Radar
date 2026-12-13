import unittest

from fr24_collector.decoder.livefeed import GrpcRpcError, decode_livefeed_body


def frame(flag, payload):
    return bytes([flag]) + len(payload).to_bytes(4, "big") + payload


class LiveFeedDecoderBridgeTests(unittest.TestCase):
    def test_valid_empty_response_decodes(self):
        body = frame(0, b"") + frame(0x80, b"grpc-status: 0\r\n")
        decoded = decode_livefeed_body(body, 12)
        self.assertEqual(decoded.request_index, 12)
        self.assertEqual(decoded.grpc_status, 0)
        self.assertEqual(decoded.feeds, ())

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
