import unittest
from datetime import datetime, timezone

from fr24_collector.archive.capture_store import CaptureRecord

from fr24_collector.network.livefeed_executor import (
    LiveFeedExecutor, LiveFeedRequestError, parse_retry_after,
)
from fr24_collector.network.rate_limiter import RateLimiter
from fr24_collector.network.retry import RetryManager
from fr24_collector.network.transport import TransportResponse


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def post(self, url, body, headers):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def response(status, content=b"", headers=None):
    return TransportResponse(status, headers or {}, content, 1.0, "HTTP/2")


def grpc_success():
    trailer = b"grpc-status: 0\r\n"
    return b"\x80" + len(trailer).to_bytes(4, "big") + trailer


class FakeCaptureStore:
    def __init__(self, fail_save=False):
        self.record = CaptureRecord(
            relative_path="live_capture.bin",
            sha256="0" * 64,
            size_bytes=10,
            captured_at=datetime.now(timezone.utc),
            request_index=1,
        )
        self.fail_save = fail_save
        self.processed = []
        self.failed = []

    def save(self, body, *, request_index):
        if self.fail_save:
            raise OSError("capture disk unavailable")
        return self.record

    def mark_processed(self, record, *, decoder_version):
        self.processed.append((record, decoder_version))

    def mark_failed(self, record, error):
        self.failed.append((record, error))


class LiveFeedExecutorTests(unittest.TestCase):
    def executor(self, transport, sleeps):
        return LiveFeedExecutor(
            transport,
            rate_limiter=RateLimiter(0),
            retry_manager=RetryManager(max_attempts=2, jitter=lambda: 0),
            sleeper=sleeps.append,
        )

    def test_success_requires_grpc_status_zero(self):
        transport = FakeTransport([response(200, grpc_success())])
        result = self.executor(transport, []).fetch(
            url="https://example.invalid", body=b"", headers={}, request_index=1,
        )
        self.assertEqual(result.grpc_status, 0)

    def test_success_saves_capture_before_decode_and_marks_processed(self):
        transport = FakeTransport([response(200, grpc_success())])
        capture_store = FakeCaptureStore()
        executor = LiveFeedExecutor(
            transport,
            rate_limiter=RateLimiter(0),
            retry_manager=RetryManager(max_attempts=1, jitter=lambda: 0),
            capture_store=capture_store,
        )
        result = executor.fetch(
            url="https://example.invalid", body=b"", headers={}, request_index=1,
        )
        self.assertEqual(result.capture_path, "live_capture.bin")
        self.assertIsNone(result.capture_error)
        self.assertEqual(len(capture_store.processed), 1)
        self.assertEqual(capture_store.processed[0][1], "fr24-protobuf-bridge/0.1")

    def test_decode_failure_marks_saved_capture_failed(self):
        transport = FakeTransport([response(200, b"\\x00\\x00\\x00\\x00\\x00")])
        capture_store = FakeCaptureStore()
        executor = LiveFeedExecutor(
            transport,
            rate_limiter=RateLimiter(0),
            retry_manager=RetryManager(max_attempts=1, jitter=lambda: 0),
            capture_store=capture_store,
        )
        with self.assertRaises(LiveFeedRequestError):
            executor.fetch(
                url="https://example.invalid", body=b"", headers={}, request_index=1,
            )
        self.assertEqual(len(capture_store.failed), 1)

    def test_capture_storage_failure_does_not_drop_valid_livefeed(self):
        transport = FakeTransport([response(200, grpc_success())])
        executor = LiveFeedExecutor(
            transport,
            rate_limiter=RateLimiter(0),
            retry_manager=RetryManager(max_attempts=1, jitter=lambda: 0),
            capture_store=FakeCaptureStore(fail_save=True),
        )
        result = executor.fetch(
            url="https://example.invalid", body=b"", headers={}, request_index=1,
        )
        self.assertEqual(result.grpc_status, 0)
        self.assertIn("capture disk unavailable", result.capture_error)

    def test_unexpected_programming_error_is_not_retried(self):
        transport = FakeTransport([RuntimeError("bug")])
        with self.assertRaises(LiveFeedRequestError):
            self.executor(transport, []).fetch(
                url="https://example.invalid", body=b"", headers={}, request_index=1,
            )
        self.assertEqual(transport.calls, 1)

    def test_http_403_stops_without_retry(self):
        transport = FakeTransport([response(403)])
        with self.assertRaises(LiveFeedRequestError):
            self.executor(transport, []).fetch(
                url="https://example.invalid", body=b"", headers={}, request_index=1,
            )
        self.assertEqual(transport.calls, 1)

    def test_429_retries_then_succeeds(self):
        transport = FakeTransport([
            response(429, headers={"retry-after": "3"}),
            response(200, grpc_success()),
        ])
        sleeps = []
        self.executor(transport, sleeps).fetch(
            url="https://example.invalid", body=b"", headers={}, request_index=1,
        )
        self.assertEqual(sleeps, [3.0])
        self.assertEqual(transport.calls, 2)

    def test_transient_grpc_status_retries(self):
        trailer = b"grpc-status: 14" + bytes([13, 10])
        transient = bytes([0x80]) + len(trailer).to_bytes(4, "big") + trailer
        transport = FakeTransport([response(200, transient), response(200, grpc_success())])
        sleeps = []
        self.executor(transport, sleeps).fetch(
            url="https://example.invalid", body=b"", headers={}, request_index=1,
        )
        self.assertEqual(transport.calls, 2)
        self.assertEqual(len(sleeps), 1)

    def test_http_200_without_grpc_trailer_is_rejected(self):
        transport = FakeTransport([response(200, b"\x00\x00\x00\x00\x00")])
        with self.assertRaises(LiveFeedRequestError):
            self.executor(transport, []).fetch(
                url="https://example.invalid", body=b"", headers={}, request_index=1,
            )

    def test_retry_after_parses_seconds(self):
        self.assertEqual(parse_retry_after("5"), 5.0)


if __name__ == "__main__":
    unittest.main()
