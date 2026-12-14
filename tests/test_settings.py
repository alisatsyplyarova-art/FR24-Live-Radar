import json
from pathlib import Path
import tempfile
import unittest

from fr24_collector.config.settings import (
    DEFAULT_SETTINGS, SettingsError, load_settings, save_settings, validate_settings,
)


class SettingsTests(unittest.TestCase):
    def test_missing_file_returns_independent_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            first = load_settings(Path(directory) / "missing.json")
            first["general"]["language"] = "en"
            second = load_settings(Path(directory) / "missing.json")
            self.assertEqual(second["general"]["language"], DEFAULT_SETTINGS["general"]["language"])

    def test_atomic_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config" / "settings.json"
            save_settings(path, DEFAULT_SETTINGS)
            self.assertEqual(load_settings(path), DEFAULT_SETTINGS)
            self.assertFalse(list(path.parent.glob("*.tmp")))

    def test_scheduled_archive_cleanup_defaults_to_disabled(self):
        self.assertFalse(DEFAULT_SETTINGS["archive"]["auto_cleanup_enabled"])
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["archive"]["auto_cleanup_enabled"] = True
        self.assertTrue(validate_settings(data)["archive"]["auto_cleanup_enabled"])
        data["archive"]["auto_cleanup_enabled"] = "yes"
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_raw_capture_retention_defaults_and_size_limit_validation(self):
        self.assertEqual(DEFAULT_SETTINGS["archive"]["raw_capture_max_size_gb"], 5)
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["archive"]["raw_capture_max_size_gb"] = 10
        self.assertEqual(validate_settings(data)["archive"]["raw_capture_max_size_gb"], 10)
        data["archive"]["raw_capture_max_size_gb"] = 0
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_secrets_are_rejected(self):
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["fr24"]["cookie"] = "must-not-be-stored"
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_invalid_interval_is_rejected(self):
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["fr24"]["livefeed_interval_seconds"] = 0
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_live_marker_freshness_setting_is_bounded(self):
        self.assertEqual(DEFAULT_SETTINGS["map"]["flight_marker_max_age_seconds"], 300)
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["map"]["flight_marker_max_age_seconds"] = 10
        with self.assertRaises(SettingsError):
            validate_settings(data)
        data["map"]["flight_marker_max_age_seconds"] = 3601
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_collector_api_defaults_and_validation(self):
        self.assertTrue(DEFAULT_SETTINGS["api"]["enabled"])
        self.assertEqual(DEFAULT_SETTINGS["api"]["host"], "0.0.0.0")
        self.assertEqual(DEFAULT_SETTINGS["api"]["port"], 8767)
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["api"]["port"] = 70000
        with self.assertRaises(SettingsError):
            validate_settings(data)
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["api"]["enabled"] = "yes"
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_map_defaults_select_online_osm_provider(self):
        self.assertEqual(DEFAULT_SETTINGS["map"]["provider"], "openstreetmap")
        self.assertTrue(DEFAULT_SETTINGS["map"]["tile_url"].startswith("https://"))

    def test_invalid_map_url_or_attribution_is_rejected(self):
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["map"]["tile_url"] = "http://tiles.example/{z}/{x}/{y}.png"
        with self.assertRaises(SettingsError):
            validate_settings(data)
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["map"]["attribution"] = ""
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_aircraft_map_card_fields_default_and_validation(self):
        fields = DEFAULT_SETTINGS["map"]["flight_card_fields"]
        self.assertTrue(fields["callsign"])
        self.assertTrue(fields["speed"])
        self.assertTrue(fields["altitude"])
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["map"]["flight_card_fields"]["speed"] = False
        self.assertFalse(validate_settings(data)["map"]["flight_card_fields"]["speed"])
        data["map"]["flight_card_fields"]["speed"] = "yes"
        with self.assertRaises(SettingsError):
            validate_settings(data)

    def test_custom_online_map_provider_is_supported(self):
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["map"]["provider"] = "custom"
        data["map"]["tile_url"] = "https://tiles.example/{z}/{x}/{y}.png"
        data["map"]["attribution"] = "Example map data"
        self.assertEqual(validate_settings(data)["map"]["provider"], "custom")

    def test_unknown_schema_is_rejected(self):
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        data["schema_version"] = 999
        with self.assertRaises(SettingsError):
            validate_settings(data)


if __name__ == "__main__":
    unittest.main()
