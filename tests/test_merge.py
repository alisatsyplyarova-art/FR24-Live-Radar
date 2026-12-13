from datetime import datetime, timedelta, timezone
import unittest

from fr24_collector.core.merge import merge_field
from fr24_collector.core.models import AcquisitionSource, Confidence, FieldValue


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, tzinfo=timezone.utc)

    def field(self, value, source=AcquisitionSource.LIVE_FEED, observed=None):
        return FieldValue(
            value, source=source, confidence=Confidence.HIGH,
            observed_at=observed or self.now,
            updated_at=observed or self.now,
        )

    def test_missing_incoming_does_not_erase(self):
        old = self.field("A")
        result = merge_field(old, None)
        self.assertIs(result.value, old)
        self.assertFalse(result.changed)

    def test_newer_value_wins_and_conflict_is_recorded(self):
        old = self.field("A")
        new = self.field("B", observed=self.now + timedelta(seconds=5))
        result = merge_field(old, new)
        self.assertEqual(result.value.value, "B")
        self.assertIsNotNone(result.conflict)

    def test_explicit_source_priority_wins_even_if_older(self):
        old = self.field("old", AcquisitionSource.FLIGHT_DETAILS, self.now)
        new = self.field("new", AcquisitionSource.LIVE_FEED, self.now + timedelta(days=1))
        result = merge_field(old, new, source_priority={"flight_details": 10, "live_feed": 1})
        self.assertEqual(result.value.value, "old")

    def test_same_value_keeps_newest_observation(self):
        old = self.field("same")
        new = self.field("same", observed=self.now + timedelta(seconds=1))
        result = merge_field(old, new)
        self.assertIs(result.value, new)
        self.assertIsNone(result.conflict)


if __name__ == "__main__":
    unittest.main()
