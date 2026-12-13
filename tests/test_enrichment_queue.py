from datetime import datetime, timedelta, timezone
import unittest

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
        queue.enqueue("other", priority=5, now=self.now)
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
