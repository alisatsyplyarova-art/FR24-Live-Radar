"""Single-cycle LiveFeed orchestration from radar area through file archive."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import itertools
import math
import threading
from typing import Callable

from ..archive.writer import ArchiveWriter
from ..archive.repositories import AircraftRepository, FlightRepository
from ..core.events import DomainEvent, EventBus
from ..core.upsert import merge_aircraft, merge_flight
from ..decoder.domain_adapter import FlightObservation, adapt_livefeed_feed
from ..network.areas import LiveFeedScheduler
from ..network.har_template import LIVEFEED_URL, build_area_request_body
from ..network.livefeed_executor import LiveFeedExecutor


@dataclass(frozen=True)
class LiveFeedCycleResult:
    area_id: str
    flight_count: int
    selected_count: int
    track_points_written: int
    archive_failures: tuple[str, ...]
    event_failures: tuple[str, ...]
    enrichment_queued: int = 0
    enrichment_failures: tuple[str, ...] = ()
    capture_path: str | None = None
    capture_error: str | None = None


class LiveFeedCollectorService:
    """Run one due radar-area request; the application owns the outer loop."""

    def __init__(
        self,
        *,
        template: bytes,
        headers: dict[str, str],
        scheduler: LiveFeedScheduler,
        executor: LiveFeedExecutor,
        aircraft_repository: AircraftRepository,
        flight_repository: FlightRepository,
        archive_writer: ArchiveWriter,
        event_bus: EventBus,
        enrichment_queue=None,
        failure_backoff_seconds: float = 10.0,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        initial_request_index: int = 0,
    ) -> None:
        if not math.isfinite(failure_backoff_seconds) or failure_backoff_seconds < 0:
            raise ValueError("failure_backoff_seconds must be finite and non-negative")
        self.template = bytes(template)
        self.headers = dict(headers)
        self.scheduler = scheduler
        self.executor = executor
        self.aircraft_repository = aircraft_repository
        self.flight_repository = flight_repository
        self.archive_writer = archive_writer
        self.event_bus = event_bus
        self.enrichment_queue = enrichment_queue
        self.failure_backoff_seconds = failure_backoff_seconds
        self.clock = clock
        self._request_sequence = itertools.count(initial_request_index)
        self._lock = threading.Lock()

    def run_once(self) -> LiveFeedCycleResult | None:
        moment = self.clock()
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("Collector clock must return timezone-aware datetime")
        moment = moment.astimezone(timezone.utc)
        area = self.scheduler.next_due(moment)
        if area is None:
            return None

        self.scheduler.mark_requested(area.area_id, moment)
        try:
            request_body = build_area_request_body(self.template, area)
            with self._lock:
                request_index = next(self._request_sequence)
            decoded = self.executor.fetch(
                url=LIVEFEED_URL,
                body=request_body,
                headers=self.headers,
                request_index=request_index,
            )
        except Exception as exc:
            self.scheduler.mark_failure(
                area.area_id,
                retry_after_seconds=self.failure_backoff_seconds,
                at=moment,
            )
            self.event_bus.publish(DomainEvent(
                "LiveFeedCycleFailed",
                entity_id=area.area_id,
                payload={"error_type": type(exc).__name__, "message": str(exc)},
                event_time=moment,
            ))
            raise

        self.scheduler.mark_success(area.area_id, moment)
        if decoded.capture_error:
            self.event_bus.publish(DomainEvent(
                "RawCaptureFailed",
                entity_id=area.area_id,
                payload={
                    "capture_path": decoded.capture_path,
                    "error": decoded.capture_error,
                },
                event_time=moment,
            ))
        elif decoded.capture_path:
            self.event_bus.publish(DomainEvent(
                "RawCaptureStored",
                entity_id=area.area_id,
                payload={"capture_path": decoded.capture_path},
                event_time=moment,
            ))
        selected_ids = {
            str(int(feed.field_1))
            for feed in decoded.selected_feeds
            if feed.field_1 is not None and int(feed.field_1) > 0
        }
        observations_by_id: dict[str, FlightObservation] = {}
        for feed in decoded.feeds:
            if feed.field_1 is None or int(feed.field_1) <= 0:
                continue
            identifier = str(int(feed.field_1))
            incoming = adapt_livefeed_feed(feed, selected=identifier in selected_ids)
            existing = observations_by_id.get(identifier)
            if existing is None:
                observations_by_id[identifier] = incoming
                continue

            merged_flight = merge_flight(existing.flight, incoming.flight)
            merged_aircraft = None
            diagnostics = list(existing.diagnostics) + list(incoming.diagnostics)
            if existing.aircraft and incoming.aircraft:
                if existing.aircraft.icao24 == incoming.aircraft.icao24:
                    merged_aircraft = merge_aircraft(existing.aircraft, incoming.aircraft)
                else:
                    diagnostics.append(
                        "Selected/ordinary feeds contain conflicting ICAO24 identities; no aircraft merge performed"
                    )
                    if merged_flight.aircraft_icao24 == existing.aircraft.icao24:
                        merged_aircraft = existing.aircraft
                    elif merged_flight.aircraft_icao24 == incoming.aircraft.icao24:
                        merged_aircraft = incoming.aircraft
            elif existing.aircraft and merged_flight.aircraft_icao24 == existing.aircraft.icao24:
                merged_aircraft = existing.aircraft
            elif incoming.aircraft and merged_flight.aircraft_icao24 == incoming.aircraft.icao24:
                merged_aircraft = incoming.aircraft

            track_points = list(existing.track_points)
            known_points = {
                (point.timestamp, point.latitude, point.longitude)
                for point in track_points
            }
            for point in incoming.track_points:
                key = (point.timestamp, point.latitude, point.longitude)
                if key not in known_points:
                    track_points.append(point)
                    known_points.add(key)
            track_points.sort(key=lambda point: point.timestamp)
            observations_by_id[identifier] = FlightObservation(
                flight=merged_flight,
                aircraft=merged_aircraft,
                track_points=tuple(track_points),
                selected=existing.selected or incoming.selected,
                fr24_data_source=(
                    incoming.fr24_data_source
                    if incoming.fr24_data_source is not None
                    else existing.fr24_data_source
                ),
                identity_decision=(
                    incoming.identity_decision
                    if incoming.identity_decision is not None
                    else existing.identity_decision
                ),
                diagnostics=tuple(dict.fromkeys(diagnostics)),
            )

        archive_failures: list[str] = []
        event_failures: list[str] = []
        enrichment_failures: list[str] = []
        enrichment_queued = 0
        track_points_written = 0
        for identifier, observation in observations_by_id.items():
            try:
                existing_flight = self.flight_repository.get_optional(identifier)
            except Exception as exc:
                archive_failures.append(
                    f"Flight {identifier} read: {type(exc).__name__}: {exc}"
                )
                continue
            flight = merge_flight(existing_flight, observation.flight) if existing_flight else observation.flight

            aircraft_to_save = None
            if observation.aircraft is not None:
                if flight.aircraft_icao24 == observation.aircraft.icao24:
                    try:
                        existing_aircraft = self.aircraft_repository.get_optional(observation.aircraft.icao24)
                    except Exception as exc:
                        archive_failures.append(
                            f"Aircraft {observation.aircraft.icao24} read: {type(exc).__name__}: {exc}"
                        )
                        continue
                    aircraft_to_save = (
                        merge_aircraft(existing_aircraft, observation.aircraft)
                        if existing_aircraft else observation.aircraft
                    )
                else:
                    archive_failures.append(
                        f"Flight {identifier}: ICAO24 conflict; Aircraft link not modified"
                    )

            if aircraft_to_save is not None:
                try:
                    self.archive_writer.save_aircraft(aircraft_to_save).result()
                except Exception as exc:
                    archive_failures.append(
                        f"Aircraft {aircraft_to_save.icao24}: {type(exc).__name__}: {exc}"
                    )
                    continue

            try:
                self.archive_writer.save_flight(flight).result()
            except Exception as exc:
                archive_failures.append(
                    f"Flight {identifier}: {type(exc).__name__}: {exc}"
                )
                continue

            for point in observation.track_points:
                try:
                    if self.archive_writer.append_track(point).result():
                        track_points_written += 1
                except Exception as exc:
                    archive_failures.append(
                        f"Track {identifier}: {type(exc).__name__}: {exc}"
                    )

            event_errors = self.event_bus.publish(DomainEvent(
                "FlightUpdated",
                entity_id=identifier,
                payload={
                    "fr24_id": identifier,
                    "icao24": flight.aircraft_icao24,
                    "selected": identifier in selected_ids,
                    "latitude": flight.latitude.value if flight.latitude else None,
                    "longitude": flight.longitude.value if flight.longitude else None,
                },
                event_time=moment,
            ))
            event_failures.extend(f"FlightUpdated {identifier}: {error}" for error in event_errors)
            if aircraft_to_save is not None:
                event_errors = self.event_bus.publish(DomainEvent(
                    "AircraftUpdated",
                    entity_id=aircraft_to_save.icao24,
                    payload={"icao24": aircraft_to_save.icao24, "fr24_id": identifier},
                    event_time=moment,
                ))
                event_failures.extend(f"AircraftUpdated {aircraft_to_save.icao24}: {error}" for error in event_errors)

            if self.enrichment_queue is not None and flight.status.value != "completed":
                missing_details = (
                    flight.aircraft_icao24 is None
                    or flight.registration is None
                    or flight.aircraft_type is None
                    or flight.origin is None
                    or flight.destination is None
                )
                if missing_details:
                    try:
                        if self.enrichment_queue.enqueue(
                            flight.fr24_id,
                            priority=10 if observation.selected else 0,
                            now=moment,
                        ):
                            enrichment_queued += 1
                    except Exception as exc:
                        message = f"Flight {identifier} enrichment queue: {type(exc).__name__}: {exc}"
                        enrichment_failures.append(message)
                        event_errors = self.event_bus.publish(DomainEvent(
                            "EnrichmentQueueFailed",
                            entity_id=identifier,
                            payload={"error": message},
                            event_time=moment,
                        ))
                        event_failures.extend(f"EnrichmentQueueFailed {identifier}: {error}" for error in event_errors)

            for diagnostic in observation.diagnostics:
                event_errors = self.event_bus.publish(DomainEvent(
                    "CollectorDiagnostic",
                    entity_id=identifier,
                    payload={"message": diagnostic},
                    event_time=moment,
                ))
                event_failures.extend(f"CollectorDiagnostic {identifier}: {error}" for error in event_errors)

        cycle_event_errors = self.event_bus.publish(DomainEvent(
            "LiveFeedCycleCompleted",
            entity_id=area.area_id,
            payload={
                "flight_count": len(observations_by_id),
                "selected_count": sum(1 for item in observations_by_id.values() if item.selected),
                "track_points_written": track_points_written,
                "archive_failure_count": len(archive_failures),
                "enrichment_queued": enrichment_queued,
                "enrichment_failure_count": len(enrichment_failures),
                "capture_path": decoded.capture_path,
                "capture_error": decoded.capture_error,
            },
            event_time=moment,
        ))
        event_failures.extend(f"LiveFeedCycleCompleted: {error}" for error in cycle_event_errors)
        return LiveFeedCycleResult(
            area_id=area.area_id,
            flight_count=len(observations_by_id),
            selected_count=sum(1 for item in observations_by_id.values() if item.selected),
            track_points_written=track_points_written,
            archive_failures=tuple(archive_failures),
            event_failures=tuple(event_failures),
            enrichment_queued=enrichment_queued,
            enrichment_failures=tuple(enrichment_failures),
            capture_path=decoded.capture_path,
            capture_error=decoded.capture_error,
        )
