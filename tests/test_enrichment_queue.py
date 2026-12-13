from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.enrichment_queue_store import EnrichmentQueueStore
from fr24_collector.network.enrichment import EnrichmentQueue


class EnrichmentQueueTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, tzinfo=timezone.utc)

    def test_priority_and_concurrency(self):
        queue = EnrichmentQueue(max_concurrency=1)
        queue.enqueue("low", priority=1, now=self.now)
        queue.enqueue("high", priority=10, now=self.now)
        first = queue.claim_next(self.now)
        self.assertEqual(first.fr24_id, "high")
        self.assertIsNone(queue.claim_next(self.now))

    def test_success_ttl_prevents_duplicate_request(self):
        queue = EnrichmentQueue(success_ttl_seconds=60)
        queue.enqueue("100", now=self.now)
        job = queue.claim_next(self.now)
        queue.complete("100", result="success", now=self.now)
        self.assertFalse(queue.enqueue("100", now=self.now + timedelta(seconds=30)))
        self.assertTrue(queue.enqueue("100", now=self.now + timedelta(seconds=61)))

    def test_not_found_has_independent_ttl(self):
        queue = EnrichmentQueue(not_found_ttl_seconds=5)
        queue.enqueue("100", now=self.now)
        queue.claim_next(self.now)
        queue.complete("100", result="not_found", now=self.now)
        self.assertFalse(queue.enqueue("100", now=self.now + timedelta(seconds=4)))
        self.assertTrue(queue.enqueue("100", now=self.now + timedelta(seconds=6)))

    def test_priority_escalation_invalidates_old_heap_entry(self):
        queue = EnrichmentQueue(success_ttl_seconds=0)
        queue.enqueue("reused", priority=1, now=self.now)
        queue.enqueue("other", priority=0, now=self.now)
        queue.enqueue("reused", priority=10, now=self.now)
        first = queue.claim_next(self.now)
        self.assertEqual(first.fr24_id, "reused")
        queue.complete("reused", result="success", now=self.now)
        queue.enqueue("reused", priority=0, now=self.now)
        second = queue.claim_next(self.now)
        self.assertEqual(second.fr24_id, "other")

    def test_delayed_high_priority_job_does_not_block_ready_job(self):
        queue = EnrichmentQueue()
        queue.enqueue("delayed", priority=100, now=self.now)
        queue.enqueue("ready", priority=1, now=self.now)
        queue._jobs["delayed"].next_attempt_at = self.now + timedelta(minutes=1)
        job = queue.claim_next(self.now)
        self.assertEqual(job.fr24_id, "ready")

    def test_pending_and_interrupted_running_jobs_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = EnrichmentQueueStore(Path(directory) / "queue.json")
            queue = EnrichmentQueue(state_store=store, max_concurrency=1)
            queue.enqueue("running", priority=10, now=self.now)
            queue.enqueue("pending", priority=1, now=self.now)
            claimed = queue.claim_next(self.now)
            self.assertEqual(claimed.fr24_id, "running")

            restored = EnrichmentQueue(state_store=store, max_concurrency=1)
            self.assertEqual(restored.stats()["pending"], 2)
            self.assertEqual(restored.stats()["running"], 0)
            self.assertEqual(restored.claim_next(self.now).fr24_id, "running")

    def test_result_ttl_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = EnrichmentQueueStore(Path(directory) / "queue.json")
            queue = EnrichmentQueue(state_store=store, success_ttl_seconds=60)
            queue.enqueue("cached", now=self.now)
            queue.claim_next(self.now)
            queue.complete("cached", result="success", now=self.now)

            restored = EnrichmentQueue(state_store=store, success_ttl_seconds=60)
            self.assertFalse(restored.enqueue("cached", now=self.now + timedelta(seconds=30)))
            self.assertTrue(restored.enqueue("cached", now=self.now + timedelta(seconds=61)))

    def test_retry_schedule_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = EnrichmentQueueStore(Path(directory) / "queue.json")
            queue = EnrichmentQueue(state_store=store)
            queue.enqueue("retry", now=self.now)
            queue.claim_next(self.now)
            retry_at = self.now + timedelta(minutes=2)
            queue.retry("retry", next_attempt_at=retry_at, error="temporary")
            restored = EnrichmentQueue(state_store=store)
            self.assertIsNone(restored.claim_next(self.now))
            self.assertEqual(restored.claim_next(retry_at).fr24_id, "retry")

    def test_persistence_failure_rolls_back_enqueue(self):
        class BrokenStore:
            def load(self):
                return None
            def save(self, state):
                raise OSError("archive unavailable")

        queue = EnrichmentQueue(state_store=BrokenStore())
        with self.assertRaisesRegex(OSError, "archive unavailable"):
            queue.enqueue("not-saved", now=self.now)
        self.assertEqual(queue.stats()["pending"], 0)

    def test_persistence_failure_rolls_back_claim(self):
        class SwitchableStore:
            def __init__(self):
                self.fail = False
            def load(self):
                return None
            def save(self, state):
                if self.fail:
                    raise OSError("archive unavailable")

        store = SwitchableStore()
        queue = EnrichmentQueue(state_store=store)
        queue.enqueue("job", now=self.now)
        store.fail = True
        with self.assertRaises(OSError):
            queue.claim_next(self.now)
        self.assertEqual(queue.stats()["pending"], 1)
        self.assertEqual(queue.stats()["running"], 0)

    def test_invalid_persisted_schema_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            path.write_text('{"schema_version":99,"jobs":[],"cache_until":{}}', encoding="utf-8")
            with self.assertRaises(ValueError):
                EnrichmentQueue(state_store=EnrichmentQueueStore(path))

    def test_negative_ttl_is_rejected(self):
        with self.assertRaises(ValueError):
            EnrichmentQueue(error_ttl_seconds=-1)

    def test_queue_capacity_is_bounded(self):
        queue = EnrichmentQueue(max_pending=1)
        queue.enqueue("1", now=self.now)
        with self.assertRaises(OverflowError):
            queue.enqueue("2", now=self.now)


if __name__ == "__main__":
    unittest.main()
