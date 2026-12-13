from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from fr24_collector.archive.repositories import (
    AircraftRepository, FlightRepository, TrackRepository,
)
from fr24_collector.archive.writer import ArchiveWriter
from fr24_collector.core.events import EventBus
from fr24_collector.core.models import Flight
from fr24_collector.decoder.flight_details import (
    FlightDetailsDataStatus, FlightDetailsGrpcError, FlightDetailsResult,
    FlightNotFoundError,
)
from fr24_collector.network.enrichment import EnrichmentQueue
from fr24_collector.network.flight_details_executor import FlightDetailsRequestError
from fr24_collector.services.flight_details_enrichment import FlightDetailsEnrichmentService


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def details_result(icao=0x71C535):
    return FlightDetailsResult(
        flight_id=123,
        icao_address=icao,
        icao_hex=f"{icao:06X}" if icao else None,
        data_status=FlightDetailsDataStatus.COMPLETE if icao else FlightDetailsDataStatus.PARTIAL,
        aircraft_info={
            "icao_address": icao,
            "registration": "N123AB",
            "aircraft_type": "A320",
            "full_description": "Airbus A320",
            "country_of_reg": 3,
            "images": ({"url": "https://example.invalid/a.jpg"},),
        },
        schedule_info={"flight_number": "AB123"},
        flight_progress={"progress_pct": 80},
        flight_info={
            "timestamp_ms": 1_700_000_000_000,
            "latitude": 51.5,
            "longitude": -0.12,
            "callsign": "ABC123",
        },
        flight_plan={"departure": "EGLL", "destination": "KJFK"},
        flight_trail_list=(),
        position_buffer=({"delta_lat": 10, "delta_lon": -20, "delta_ms": 1000},),
        raw_payload_hex="",
    )


class FakeExecutor:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def fetch(self, flight_id, **kwargs):
        self.calls.append((flight_id, kwargs))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class FlightDetailsEnrichmentServiceTests(unittest.TestCase):
    def setup_service(self, directory, outcome):
        root = Path(directory)
        aircraft_repo = AircraftRepository(root)
        flight_repo = FlightRepository(root)
        track_repo = TrackRepository(root)
        writer = ArchiveWriter(aircraft_repo, flight_repo, track_repo)
        queue = EnrichmentQueue()
        executor = FakeExecutor(outcome)
        events = []
        bus = EventBus()
        bus.subscribe("*", events.append)
        service = FlightDetailsEnrichmentService(
            queue=queue,
            executor=executor,
            aircraft_repository=aircraft_repo,
            flight_repository=flight_repo,
            archive_writer=writer,
            event_bus=bus,
            retry_delay_seconds=60,
            clock=lambda: NOW,
        )
        return service, queue, executor, aircraft_repo, flight_repo, track_repo, writer, events

    def test_success_creates_and_links_aircraft_and_archives_trail(self):
        with tempfile.TemporaryDirectory() as directory:
            service, queue, executor, aircraft_repo, flight_repo, track_repo, writer, events = self.setup_service(
                directory, details_result(),
            )
            queue.enqueue("123", now=NOW)
            try:
                result = service.run_once()
            finally:
                writer.close()
            flight = flight_repo.get("123")
            aircraft = aircraft_repo.get("71C535")
            self.assertEqual(result.outcome, "success")
            self.assertEqual(flight.aircraft_icao24, "71C535")
            self.assertEqual(flight.flight_number.value, "AB123")
            self.assertEqual(aircraft.flight_ids, {"123"})
            self.assertEqual(len(aircraft.image_records), 1)
            self.assertEqual(len(track_repo.list("123")), 1)
            self.assertEqual(queue.stats()["completed"], 1)
            self.assertTrue(any(event.event_type == "FlightDetailsEnriched" for event in events))

    def test_not_found_is_cached_without_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            service, queue, executor, aircraft_repo, flight_repo, track_repo, writer, events = self.setup_service(
                directory, FlightNotFoundError("not found"),
            )
            queue.enqueue("123", now=NOW)
            try:
                result = service.run_once()
            finally:
                writer.close()
            self.assertEqual(result.outcome, "not_found")
            self.assertEqual(queue.stats()["not_found"], 1)
            self.assertEqual(executor.calls[0][0], 123)

    def test_transient_grpc_failure_is_rescheduled(self):
        with tempfile.TemporaryDirectory() as directory:
            service, queue, executor, aircraft_repo, flight_repo, track_repo, writer, events = self.setup_service(
                directory, FlightDetailsGrpcError(14, "unavailable"),
            )
            queue.enqueue("123", now=NOW)
            try:
                result = service.run_once()
                self.assertEqual(result.outcome, "retry")
                self.assertEqual(queue.stats()["pending"], 1)
                self.assertIsNone(service.run_once())
            finally:
                writer.close()

    def test_icao_conflict_is_recorded_without_relinking(self):
        with tempfile.TemporaryDirectory() as directory:
            service, queue, executor, aircraft_repo, flight_repo, track_repo, writer, events = self.setup_service(
                directory, details_result(),
            )
            flight_repo.save(Flight("123", aircraft_icao24="A1B2C3"))
            queue.enqueue("123", now=NOW)
            try:
                result = service.run_once()
            finally:
                writer.close()
            flight = flight_repo.get("123")
            self.assertEqual(flight.aircraft_icao24, "A1B2C3")
            self.assertTrue(any(item["type"] == "flight_details_icao24_conflict" for item in flight.conflicts))
            self.assertIsNone(aircraft_repo.get_optional("71C535"))
            self.assertEqual(result.outcome, "success")

    def test_retryable_transport_exhaustion_is_persistently_rescheduled(self):
        with tempfile.TemporaryDirectory() as directory:
            service, queue, executor, aircraft_repo, flight_repo, track_repo, writer, events = self.setup_service(
                directory, FlightDetailsRequestError("retry limit reached", retryable=True),
            )
            queue.enqueue("123", now=NOW)
            try:
                result = service.run_once()
                self.assertEqual(result.outcome, "retry")
                self.assertEqual(queue.stats()["pending"], 1)
            finally:
                writer.close()


if __name__ == "__main__":
    unittest.main()
