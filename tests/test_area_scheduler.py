from datetime import datetime, timedelta, timezone
import unittest

from fr24_collector.network.areas import LiveFeedScheduler, RadarArea


class AreaSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, tzinfo=timezone.utc)

    def area(self, area_id, priority=0, interval=10):
        return RadarArea(area_id, area_id, 40, 50, 100, interval_seconds=interval, priority=priority)

    def test_priority_then_oldest_request(self):
        low = self.area("low", priority=0)
        high = self.area("high", priority=10)
        scheduler = LiveFeedScheduler([low, high])
        self.assertEqual(scheduler.next_due(self.now).area_id, "high")
        scheduler.mark_requested("high", self.now)
        self.assertEqual(scheduler.next_due(self.now).area_id, "low")

    def test_area_not_due_until_interval(self):
        area = self.area("one", interval=20)
        scheduler = LiveFeedScheduler([area])
        scheduler.mark_requested("one", self.now)
        self.assertIsNone(scheduler.next_due(self.now + timedelta(seconds=19)))
        self.assertEqual(scheduler.next_due(self.now + timedelta(seconds=20)).area_id, "one")

    def test_failure_sets_retry_time_and_counts(self):
        scheduler = LiveFeedScheduler([self.area("one")])
        scheduler.mark_failure("one", retry_after_seconds=30, at=self.now)
        self.assertEqual(scheduler.areas[0].consecutive_failures, 1)
        self.assertIsNone(scheduler.next_due(self.now + timedelta(seconds=29)))
        self.assertIsNotNone(scheduler.next_due(self.now + timedelta(seconds=30)))

    def test_non_finite_area_values_are_rejected(self):
        with self.assertRaises(ValueError):
            RadarArea("nan", "nan", float("nan"), 0, 100)
        with self.assertRaises(ValueError):
            RadarArea("inf", "inf", 0, 0, 100, interval_seconds=float("inf"))

    def test_non_finite_retry_delay_is_rejected(self):
        scheduler = LiveFeedScheduler([self.area("one")])
        with self.assertRaises(ValueError):
            scheduler.mark_failure("one", retry_after_seconds=float("nan"), at=self.now)

    def test_invalid_area_is_rejected(self):
        with self.assertRaises(ValueError):
            RadarArea("bad", "bad", 91, 0, 100)


if __name__ == "__main__":
    unittest.main()
