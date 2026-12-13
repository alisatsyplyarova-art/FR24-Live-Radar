import unittest

from fr24_collector.decoder.flight_details import FlightNotFoundError
from fr24_collector.network.flight_details_executor import (
    FlightDetailsExecutor, FlightDetailsRequestError,
)
from fr24_collector.network.rate_limiter import RateLimiter
from fr24_collector.network.retry import RetryManager
from fr24_collector.network.transport import TransportResponse
from protobuf_parser import encode_varint


def varint_field(number, value):
    return encode_varint(number << 3) + encode_varint(value)


def message_field(number, payload):
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def grpc_response(status=0):
    aircraft = varint_field(1, 0x71C535)
    payload = message_field(1, aircraft)
    data_frame = bytes([0]) + len(payload).to_bytes(4, "big") + payload
    trailer = b"grpc-status: " + str(status).encode("ascii") + bytes([13, 10])
    return data_frame + bytes([0x80]) + len(trailer).to_bytes(4, "big") + trailer


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.requests = []

    def post(self, url, body, headers):
        self.calls += 1
        self.requests.append((url, body, headers))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def response(status, content=b"", headers=None):
    return TransportResponse(status, headers or {}, content, 1.0, "HTTP/2")


class FlightDetailsExecutorTests(unittest.TestCase):
    def executor(self, transport, sleeps):
        return FlightDetailsExecutor(
            transport,
            headers={"content-type": "application/grpc-web+proto"},
            rate_limiter=RateLimiter(0),
            retry_manager=RetryManager(max_attempts=2, jitter=lambda: 0),
            sleeper=sleeps.append,
        )

    def test_success_decodes_result_and_builds_request(self):
        transport = FakeTransport([response(200, grpc_response())])
        result = self.executor(transport, []).fetch(123456789)
        self.assertEqual(result.icao_hex, "71C535")
        url, body, headers = transport.requests[0]
        self.assertTrue(url.endswith("/FlightDetails"))
        self.assertEqual(body[0], 0)
        self.assertIn("content-type", headers)

    def test_429_honors_retry_after_then_succeeds(self):
        transport = FakeTransport([
            response(429, headers={"retry-after": "4"}),
            response(200, grpc_response()),
        ])
        sleeps = []
        self.executor(transport, sleeps).fetch(123456789)
        self.assertEqual(sleeps, [4.0])
        self.assertEqual(transport.calls, 2)

    def test_403_stops_without_retry(self):
        transport = FakeTransport([response(403)])
        with self.assertRaises(FlightDetailsRequestError):
            self.executor(transport, []).fetch(123456789)
        self.assertEqual(transport.calls, 1)

    def test_transient_grpc_status_retries(self):
        transport = FakeTransport([
            response(200, grpc_response(status=14)),
            response(200, grpc_response()),
        ])
        sleeps = []
        self.executor(transport, sleeps).fetch(123456789)
        self.assertEqual(transport.calls, 2)
        self.assertEqual(len(sleeps), 1)

    def test_not_found_is_not_retried(self):
        transport = FakeTransport([response(200, grpc_response(status=5))])
        with self.assertRaises(FlightNotFoundError):
            self.executor(transport, []).fetch(123456789)
        self.assertEqual(transport.calls, 1)


if __name__ == "__main__":
    unittest.main()
