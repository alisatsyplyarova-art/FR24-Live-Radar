from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.repositories import (
    AircraftRepository, FlightRepository, TrackRepository,
)
from fr24_collector.archive.writer import ArchiveWriter
from fr24_collector.core.events import EventBus
from fr24_collector.decoder.livefeed import DecodedLiveFeed
from fr24_collector.network.areas import LiveFeedScheduler, RadarArea
from fr24_collector.services.livefeed_collector import LiveFeedCollectorService
from model import Feed, TrackPoint as DecodedTrackPoint, SourceRef


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def varint_field(number, value):
    from protobuf_parser import encode_varint
    return encode_varint(number << 3) + encode_varint(value)


def length_field(number, payload):
    from protobuf_parser import encode_varint
    return encode_varint((number << 3) | 2) + encode_varint(len(payload)) + payload


def fixed32_field(number, value):
    import struct
    from protobuf_parser import encode_varint
    return encode_varint((number << 3) | 5) + struct.pack("<f", value)


def request_template():
    bounds = b"".join(fixed32_field(n, v) for n, v in (
        (1, 50.0), (2, 30.0), (3, 40.0), (4, 60.0),
    ))
    payload = length_field(1, bounds)
    return bytes([0]) + len(payload).to_bytes(4, "big") + payload


def feed(fr24_id, callsign, timestamp_ms):
    return Feed(
        field_1=fr24_id,
        field_2=51.5,
        field_3=-0.12,
        field_4=270,
        field_5=35000,
        field_6=440,
        field_9=timestamp_ms // 1000,
        field_10=False,
        field_11=callsign,
        field_12=7,
        field_15=timestamp_ms,
        track=[DecodedTrackPoint(
            latitude=51.5,
            longitude=-0.12,
            timestamp=timestamp_ms,
            source_frame=0,
            raw_fields={"kind": "current"},
        )],
        source=SourceRef(http_record_index=1, frame_index=0, protobuf_message_index=0),
    )


class FakeExecutor:
    def __init__(self, decoded=None, error=None):
        self.decoded = decoded
        self.error = error
        self.calls = []

    def fetch(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.decoded


class LiveFeedCollectorServiceTests(unittest.TestCase):
    def test_one_cycle_deduplicates_and_prefers_selected_feed(self):
        ordinary = feed(100, "OLD100", 1_700_000_000_000)
        selected = feed(100, "NEW100", 1_700_000_001_000)
        decoded = DecodedLiveFeed(
            responses=(),
            feeds=(ordinary, selected),
            selected_feeds=(selected,),
            request_index=0,
            grpc_status=0,
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            aircraft_repo = AircraftRepository(root)
            flight_repo = FlightRepository(root)
            track_repo = TrackRepository(root)
            writer = ArchiveWriter(aircraft_repo, flight_repo, track_repo)
            scheduler = LiveFeedScheduler([
                RadarArea("area-1", "Area 1", 40, 50, 100),
            ])
            events = []
            bus = EventBus()
            bus.subscribe("*", events.append)
            executor = FakeExecutor(decoded=decoded)
            service = LiveFeedCollectorService(
                template=request_template(),
                headers={"content-type": "application/grpc-web+proto"},
                scheduler=scheduler,
                executor=executor,
                aircraft_repository=aircraft_repo,
                flight_repository=flight_repo,
                archive_writer=writer,
                event_bus=bus,
                clock=lambda: NOW,
            )
            try:
                result = service.run_once()
            finally:
                writer.close()

            stored = flight_repo.get("100")
            self.assertEqual(result.flight_count, 1)
            self.assertEqual(result.selected_count, 1)
            self.assertEqual(result.track_points_written, 1)
            self.assertEqual(stored.callsign.value, "NEW100")
            self.assertEqual(len(track_repo.list("100")), 1)
            self.assertEqual(scheduler.areas[0].last_success_at, NOW)
            self.assertTrue(any(event.event_type == "FlightUpdated" for event in events))
            self.assertTrue(executor.calls[0]["body"].startswith(bytes([0])))

    def test_corrupt_existing_flight_file_is_not_overwritten(self):
        ordinary = feed(100, "ABC100", 1_700_000_000_000)
        decoded = DecodedLiveFeed((), (ordinary,), (), 0, 0)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            flight_dir = root / "flights"
            flight_dir.mkdir()
            corrupt = flight_dir / "100.json"
            original = b"{corrupt-json"
            corrupt.write_bytes(original)
            aircraft_repo = AircraftRepository(root)
            flight_repo = FlightRepository(root)
            track_repo = TrackRepository(root)
            writer = ArchiveWriter(aircraft_repo, flight_repo, track_repo)
            service = LiveFeedCollectorService(
                template=request_template(), headers={}, scheduler=LiveFeedScheduler([
                    RadarArea("area-1", "Area 1", 40, 50, 100),
                ]), executor=FakeExecutor(decoded=decoded),
                aircraft_repository=aircraft_repo, flight_repository=flight_repo,
                archive_writer=writer, event_bus=EventBus(), clock=lambda: NOW,
            )
            try:
                result = service.run_once()
            finally:
                writer.close()
            self.assertEqual(corrupt.read_bytes(), original)
            self.assertTrue(any("Flight 100 read" in item for item in result.archive_failures))

    def test_no_due_area_does_not_send_request(self):
        executor = FakeExecutor(decoded=DecodedLiveFeed((), (), (), 0, 0))
        with tempfile.TemporaryDirectory() as directory:
            aircraft_repo = AircraftRepository(directory)
            flight_repo = FlightRepository(directory)
            track_repo = TrackRepository(directory)
            writer = ArchiveWriter(aircraft_repo, flight_repo, track_repo)
            scheduler = LiveFeedScheduler([
                RadarArea("area-1", "Area 1", 40, 50, 100, enabled=False),
            ])
            service = LiveFeedCollectorService(
                template=request_template(), headers={}, scheduler=scheduler,
                executor=executor, aircraft_repository=aircraft_repo,
                flight_repository=flight_repo, archive_writer=writer,
                event_bus=EventBus(), clock=lambda: NOW,
            )
            try:
                self.assertIsNone(service.run_once())
                self.assertEqual(executor.calls, [])
            finally:
                writer.close()

    def test_network_failure_updates_scheduler_and_emits_event(self):
        executor = FakeExecutor(error=RuntimeError("network down"))
        with tempfile.TemporaryDirectory() as directory:
            aircraft_repo = AircraftRepository(directory)
            flight_repo = FlightRepository(directory)
            track_repo = TrackRepository(directory)
            writer = ArchiveWriter(aircraft_repo, flight_repo, track_repo)
            scheduler = LiveFeedScheduler([
                RadarArea("area-1", "Area 1", 40, 50, 100),
            ])
            events = []
            bus = EventBus()
            bus.subscribe("*", events.append)
            service = LiveFeedCollectorService(
                template=request_template(), headers={}, scheduler=scheduler,
                executor=executor, aircraft_repository=aircraft_repo,
                flight_repository=flight_repo, archive_writer=writer,
                event_bus=bus, clock=lambda: NOW,
            )
            try:
                with self.assertRaises(RuntimeError):
                    service.run_once()
                self.assertEqual(scheduler.areas[0].consecutive_failures, 1)
                self.assertTrue(any(event.event_type == "LiveFeedCycleFailed" for event in events))
            finally:
                writer.close()


if __name__ == "__main__":
    unittest.main()
