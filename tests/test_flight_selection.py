import unittest

from fr24_collector.gui.main_window import merge_flight_selection_payload


class FlightSelectionPayloadTests(unittest.TestCase):
    def test_persisted_archive_fills_partial_event_cache(self):
        cached = {"fr24_id": "123", "latitude": 54.9}
        stored = {
            "fr24_id": "123",
            "callsign": "AZE123",
            "altitude": 31000,
            "speed": 440,
        }
        result = merge_flight_selection_payload(cached, stored, None)
        self.assertEqual(result["callsign"], "AZE123")
        self.assertEqual(result["altitude"], 31000)
        self.assertEqual(result["speed"], 440)
        self.assertEqual(result["latitude"], 54.9)

    def test_live_marker_values_override_archive_without_erasing_other_fields(self):
        cached = {"fr24_id": "123", "callsign": "OLD", "registration": "4K-AZ01"}
        stored = {"fr24_id": "123", "callsign": "ARCHIVE", "altitude": 32000}
        marker = {"fr24_id": "123", "callsign": "LIVE", "altitude": None, "track": 275}
        result = merge_flight_selection_payload(cached, stored, marker)
        self.assertEqual(result["callsign"], "LIVE")
        self.assertEqual(result["registration"], "4K-AZ01")
        self.assertEqual(result["altitude"], 32000)
        self.assertEqual(result["track"], 275)

    def test_empty_sources_return_empty_payload(self):
        self.assertEqual(merge_flight_selection_payload(None, None, None), {})

    def test_empty_marker_strings_do_not_erase_archive_values(self):
        cached = {"fr24_id": "123", "registration": "4K-AZ01", "callsign": "AZE123"}
        stored = {"registration": "4K-AZ01", "aircraft_type": "A320"}
        marker = {"registration": "", "callsign": "   ", "aircraft_type": None, "on_ground": False}
        result = merge_flight_selection_payload(cached, stored, marker)
        self.assertEqual(result["registration"], "4K-AZ01")
        self.assertEqual(result["callsign"], "AZE123")
        self.assertEqual(result["aircraft_type"], "A320")
        self.assertIs(result["on_ground"], False)


if __name__ == "__main__":
    unittest.main()
