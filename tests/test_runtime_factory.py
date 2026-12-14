import json
from pathlib import Path
import tempfile
import unittest
import socket

from fr24_collector.config.settings import DEFAULT_SETTINGS, save_settings
from fr24_collector.network.har_template import LIVEFEED_URL
from fr24_collector.network.areas import RadarArea
from fr24_collector.services.runtime import RuntimeConfigurationError, create_runtime
from protobuf_parser import encode_varint
from fr24_collector.network.har_template import HarTemplateError


def length_field(number, payload):
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def fixed32_field(number, value):
    import struct
    return encode_varint((number << 3) | 5) + struct.pack("<f", value)


def request_template():
    bounds = b"".join(fixed32_field(number, value) for number, value in (
        (1, 50.0), (2, 30.0), (3, 40.0), (4, 60.0),
    ))
    payload = length_field(1, bounds)
    return bytes([0]) + len(payload).to_bytes(4, "big") + payload


class FakeTransport:
    def __init__(self, timeout):
        self.timeout = timeout
        self.closed = False
    def post(self, url, body, headers):
        raise AssertionError("Runtime test must not send network requests")
    def close(self):
        self.closed = True


class RuntimeFactoryTests(unittest.TestCase):
    def make_settings(self, root, *, with_area=True):
        har_path = root / "capture.har"
        headers = [
            {"name": "content-type", "value": "application/grpc-web+proto"},
            {"name": "Cookie", "value": "do-not-retain"},
            {"name": "Authorization", "value": "do-not-retain"},
        ]
        har = {"log": {"entries": [{
            "request": {
                "url": LIVEFEED_URL,
                "method": "POST",
                "postData": {"text": request_template().decode("latin1")},
                "headers": headers,
            }
        }]}}
        har_path.write_text(json.dumps(har), encoding="utf-8")
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        settings["fr24"]["har_path"] = str(har_path)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            settings["api"]["port"] = probe.getsockname()[1]
        if with_area:
            settings["radar"]["areas"] = [{
                "area_id": "main",
                "name": "Main radar",
                "latitude": 40,
                "longitude": 50,
                "radius_km": 100,
                "interval_seconds": 10,
                "priority": 1,
                "enabled": True,
            }]
        path = root / "FR24Collector" / "config" / "settings.json"
        save_settings(path, settings)
        return path

    def test_builds_runtime_and_closes_resources_before_first_start(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.make_settings(Path(directory))
            transports = []
            def factory(timeout):
                transport = FakeTransport(timeout)
                transports.append(transport)
                return transport

            runtime = create_runtime(path, transport_factory=factory)
            self.assertEqual(len(transports), 1)
            self.assertIsNotNone(runtime.application_core.livefeed_service)
            self.assertIsNotNone(runtime.application_core.enrichment_service)
            self.assertIsNotNone(runtime.api_server)
            self.assertTrue(runtime.api_server.running)
            self.assertTrue(any(url.endswith(f":{runtime.api_server.bound_port}") for url in runtime.api_server.urls()))
            runtime.api_server.area_request_callback(54.91, 82.33, 50.0)
            api_area = next(area for area in runtime.scheduler.areas if area.area_id == "api-v2")
            self.assertAlmostEqual(api_area.radius_km, 92.6)
            self.assertEqual(api_area.priority, 100)
            self.assertIsNotNone(runtime.application_core.maintenance_service)
            self.assertIsNotNone(runtime.raw_capture_retention_manager)
            self.assertIs(
                runtime.raw_capture_retention_manager,
                runtime.maintenance_service.raw_capture_manager,
            )
            self.assertEqual(
                runtime.raw_capture_retention_manager.policy.max_size_bytes,
                5 * 1024**3,
            )
            self.assertFalse(runtime.application_core.maintenance_service.auto_cleanup_enabled)
            self.assertIs(runtime.retention_manager, runtime.application_core.maintenance_service.manager)
            self.assertEqual(runtime.aircraft_repository.directory, runtime.root / "archive" / "aircraft")
            self.assertEqual(runtime.flight_repository.directory, runtime.root / "archive" / "flights")
            self.assertEqual(runtime.track_repository.directory, runtime.root / "archive" / "tracks")
            service = runtime.application_core.livefeed_service
            self.assertIs(runtime.scheduler, service.scheduler)
            runtime.scheduler.add_or_update(RadarArea("main", "Baku", 40.4675, 50.0467, 100))
            self.assertEqual(runtime.scheduler.areas[0].name, "Baku")
            self.assertEqual(runtime.scheduler.areas[0].latitude, 40.4675)
            self.assertNotIn("Cookie", service.headers)
            self.assertNotIn("Authorization", service.headers)
            self.assertIn("content-type", {key.lower() for key in service.headers})
            self.assertTrue(runtime.application_core.stop(timeout=2))
            self.assertFalse(runtime.api_server.running)
            self.assertTrue(transports[0].closed)

    def test_missing_har_or_radar_area_prevents_runtime_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.make_settings(root, with_area=False)
            with self.assertRaises(RuntimeConfigurationError):
                create_runtime(path, transport_factory=FakeTransport)

    def test_scheduled_retention_can_be_explicitly_enabled(self):
        from fr24_collector.config.settings import load_settings
        with tempfile.TemporaryDirectory() as directory:
            path = self.make_settings(Path(directory))
            settings = load_settings(path)
            settings["archive"]["auto_cleanup_enabled"] = True
            save_settings(path, settings)
            runtime = create_runtime(path, transport_factory=FakeTransport)
            self.assertTrue(runtime.application_core.maintenance_service.auto_cleanup_enabled)
            self.assertTrue(runtime.application_core.stop(timeout=2))

    def test_auto_cleanup_is_opt_in_and_runtime_setting_is_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.make_settings(Path(directory))
            from fr24_collector.config.settings import load_settings
            settings = load_settings(path)
            settings["archive"]["auto_cleanup_enabled"] = True
            save_settings(path, settings)
            runtime = create_runtime(path, transport_factory=FakeTransport)
            self.assertTrue(runtime.maintenance_service.auto_cleanup_enabled)
            self.assertIs(runtime.application_core.maintenance_service, runtime.maintenance_service)
            self.assertTrue(runtime.application_core.stop(timeout=2))

    def test_enrichment_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.make_settings(Path(directory))
            from fr24_collector.config.settings import load_settings
            settings = load_settings(path)
            settings["enrichment"]["enabled"] = False
            save_settings(path, settings)
            runtime = create_runtime(path, transport_factory=FakeTransport)
            self.assertIsNone(runtime.application_core.enrichment_service)
            self.assertTrue(runtime.application_core.stop(timeout=2))


if __name__ == "__main__":
    unittest.main()
