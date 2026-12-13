from dataclasses import dataclass
import threading
import unittest

from fr24_collector.core.application import ApplicationCore, ApplicationState
from fr24_collector.core.events import EventBus


class CountingService:
    def __init__(self):
        self.calls = 0
        self.called = threading.Event()

    def run_once(self):
        self.calls += 1
        self.called.set()
        return None


class ApplicationCoreTests(unittest.TestCase):
    def test_start_runs_worker_and_stop_is_graceful(self):
        service = CountingService()
        events = []
        bus = EventBus()
        bus.subscribe("*", events.append)
        app = ApplicationCore(
            livefeed_service=service,
            event_bus=bus,
            livefeed_idle_seconds=0.01,
        )
        app.start()
        self.assertTrue(service.called.wait(1))
        self.assertTrue(app.stop(timeout=1))
        self.assertEqual(app.state, ApplicationState.STOPPED)
        self.assertGreaterEqual(service.calls, 1)
        states = [event.payload.get("state") for event in events if event.event_type == "ApplicationStateChanged"]
        self.assertEqual(states, ["running", "stopping", "stopped"])

    def test_worker_errors_are_reported_and_loop_continues(self):
        class FlakyService:
            def __init__(self):
                self.calls = 0
                self.recovered = threading.Event()
            def run_once(self):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("temporary")
                self.recovered.set()
                return None

        service = FlakyService()
        events = []
        bus = EventBus()
        bus.subscribe("*", events.append)
        app = ApplicationCore(
            enrichment_service=service,
            event_bus=bus,
            enrichment_idle_seconds=0.01,
            error_backoff_seconds=0.01,
        )
        app.start()
        try:
            self.assertTrue(service.recovered.wait(1))
            self.assertTrue(any(event.event_type == "WorkerError" for event in events))
        finally:
            self.assertTrue(app.stop(timeout=1))

    def test_stop_timeout_can_be_completed_after_blocking_call_returns(self):
        entered = threading.Event()
        release = threading.Event()

        class BlockingService:
            def run_once(self):
                entered.set()
                release.wait(2)
                return None

        app = ApplicationCore(livefeed_service=BlockingService())
        app.start()
        self.assertTrue(entered.wait(1))
        self.assertFalse(app.stop(timeout=0.01))
        self.assertEqual(app.state, ApplicationState.STOPPING)
        release.set()
        self.assertTrue(app.stop(timeout=1))
        self.assertEqual(app.state, ApplicationState.STOPPED)

    def test_start_after_stop_recreates_worker_threads(self):
        service = CountingService()
        app = ApplicationCore(livefeed_service=service, livefeed_idle_seconds=0.01)
        app.start()
        self.assertTrue(service.called.wait(1))
        self.assertTrue(app.stop(timeout=1))
        first_count = service.calls
        service.called.clear()
        app.start()
        self.assertTrue(service.called.wait(1))
        self.assertTrue(app.stop(timeout=1))
        self.assertGreater(service.calls, first_count)

    def test_closeables_are_closed_only_after_workers_stop(self):
        service = CountingService()
        class Resource:
            def __init__(self):
                self.closed = False
            def close(self):
                self.closed = True

        resource = Resource()
        app = ApplicationCore(
            livefeed_service=service,
            closeables=[resource],
            livefeed_idle_seconds=0.01,
        )
        app.start()
        self.assertTrue(service.called.wait(1))
        self.assertTrue(app.stop(timeout=1))
        self.assertTrue(resource.closed)
        with self.assertRaises(RuntimeError):
            app.start()

    def test_resources_are_closed_if_workers_never_started(self):
        class Resource:
            def __init__(self):
                self.closed = False
            def close(self):
                self.closed = True

        resource = Resource()
        app = ApplicationCore(livefeed_service=CountingService(), closeables=[resource])
        self.assertTrue(app.stop(timeout=1))
        self.assertTrue(resource.closed)
        self.assertEqual(app.state, ApplicationState.STOPPED)

    def test_requires_at_least_one_service(self):
        with self.assertRaises(ValueError):
            ApplicationCore()


if __name__ == "__main__":
    unittest.main()
