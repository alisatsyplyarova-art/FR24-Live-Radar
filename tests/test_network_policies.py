import unittest

from fr24_collector.network.connection import ConnectionMonitor, ConnectionState
from fr24_collector.network.retry import RetryManager
from fr24_collector.network.transport import sanitize_request_headers


class RetryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.retry = RetryManager(base_delay_seconds=2, max_delay_seconds=30, max_attempts=3, jitter=lambda: 0)

    def test_401_and_403_pause_without_retry(self):
        for status in (401, 403):
            decision = self.retry.decide(attempt=0, http_status=status)
            self.assertFalse(decision.retry)
            self.assertEqual(decision.action, "pause_and_notify")

    def test_429_honors_retry_after(self):
        decision = self.retry.decide(attempt=0, http_status=429, retry_after_seconds=17)
        self.assertEqual(decision.delay_seconds, 17)


    def test_429_retry_limit_stops(self):
        decision = self.retry.decide(attempt=3, http_status=429, retry_after_seconds=10)
        self.assertFalse(decision.retry)
        self.assertEqual(decision.action, "stop_retries")

    def test_5xx_uses_bounded_backoff(self):
        decision = self.retry.decide(attempt=1, http_status=503)
        self.assertTrue(decision.retry)
        self.assertEqual(decision.delay_seconds, 4)

    def test_retry_limit_stops(self):
        decision = self.retry.decide(attempt=3, http_status=503)
        self.assertFalse(decision.retry)
        self.assertEqual(decision.action, "stop_retries")


class HeaderSecurityTests(unittest.TestCase):
    def test_sensitive_headers_are_removed(self):
        safe = sanitize_request_headers({
            "content-type": "application/grpc-web+proto",
            "Cookie": "private",
            "Authorization": "Bearer private",
            "x-user-agent": "test",
        })
        self.assertNotIn("Cookie", safe)
        self.assertNotIn("Authorization", safe)
        self.assertEqual(len(safe), 2)


class ConnectionMonitorTests(unittest.TestCase):
    def test_state_transitions_and_failure_tracking(self):
        monitor = ConnectionMonitor()
        monitor.transition(ConnectionState.CONNECTING)
        monitor.transition(ConnectionState.ONLINE)
        monitor.record_failure("timeout")
        self.assertEqual(monitor.state, ConnectionState.RECONNECTING)
        self.assertEqual(monitor.consecutive_failures, 1)
        monitor.transition(ConnectionState.ONLINE)
        self.assertEqual(monitor.consecutive_failures, 0)


if __name__ == "__main__":
    unittest.main()
