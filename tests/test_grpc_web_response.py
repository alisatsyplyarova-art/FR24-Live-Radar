import unittest

from fr24_collector.network.grpc_web_response import parse_grpc_web_response


def frame(flag, payload):
    return bytes([flag]) + len(payload).to_bytes(4, "big") + payload


class GrpcWebResponseTests(unittest.TestCase):
    def test_success_status_and_data_frame(self):
        body = frame(0, b"payload") + frame(0x80, b"grpc-status: 0\r\n")
        result = parse_grpc_web_response(body)
        self.assertEqual(result.data_frames, (b"payload",))
        self.assertEqual(result.grpc_status, 0)
        self.assertTrue(result.rpc_succeeded)

    def test_rpc_error_is_not_success(self):
        result = parse_grpc_web_response(frame(0x80, b"grpc-status: 7\r\ngrpc-message: denied\r\n"))
        self.assertEqual(result.grpc_status, 7)
        self.assertFalse(result.rpc_succeeded)
        self.assertEqual(result.grpc_message, "denied")

    def test_missing_status_is_not_success(self):
        result = parse_grpc_web_response(frame(0, b"payload"))
        self.assertIsNone(result.grpc_status)
        self.assertFalse(result.rpc_succeeded)

    def test_compressed_frame_is_reported_not_decoded(self):
        result = parse_grpc_web_response(frame(1, b"compressed") + frame(0x80, b"grpc-status: 0\r\n"))
        self.assertEqual(result.compressed_frames, (0,))
        self.assertTrue(result.rpc_succeeded)

    def test_malformed_status_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_grpc_web_response(frame(0x80, b"grpc-status: nope\r\n"))


if __name__ == "__main__":
    unittest.main()
