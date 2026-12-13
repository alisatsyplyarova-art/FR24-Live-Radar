"""Single-job FlightDetails enrichment service backed by persistent queue."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Callable

from ..archive.repositories import AircraftRepository, FlightRepository
from ..archive.writer import ArchiveWriter
from ..core.events import DomainEvent, EventBus
from ..core.models import Flight, FlightStatus
from ..decoder.flight_details_adapter import apply_flight_details
from ..decoder.flight_details import (
    FlightDetailsError, FlightDetailsGrpcError, FlightNotFoundError,
)
from ..network.enrichment import EnrichmentQueue
from ..network.flight_details_executor import (
    FlightDetailsExecutor, FlightDetailsRequestError,
)


@dataclass(frozen=True)
class EnrichmentCycleResult:
    fr24_id: str
    outcome: str
    identity_linked: bool = False
    track_points_written: int = 0
    error: str | None = None


class FlightDetailsEnrichmentService:
    """Run one queued FlightDetails job; caller owns the continuous worker loop."""

    def __init__(
        self,
        *,
        queue: EnrichmentQueue,
        executor: FlightDetailsExecutor,
        aircraft_repository: AircraftRepository,
        flight_repository: FlightRepository,
        archive_writer: ArchiveWriter,
        event_bus: EventBus,
        retry_delay_seconds: float = 60.0,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if not math.isfinite(retry_delay_seconds) or retry_delay_seconds < 1:
            raise ValueError("retry_delay_seconds must be finite and >= 1")
        self.queue = queue
        self.executor = executor
        self.aircraft_repository = aircraft_repository
        self.flight_repository = flight_repository
        self.archive_writer = archive_writer
        self.event_bus = event_bus
        self.retry_delay_seconds = retry_delay_seconds
        self.clock = clock

    def enqueue_if_needed(self, flight: Flight, *, priority: int = 0) -> bool:
        if flight.status is FlightStatus.COMPLETED:
            return False
        missing = any(value is None for value in (
            flight.aircraft_icao24,
            flight.registration,
            flight.aircraft_type,
            flight.origin,
            flight.destination,
        ))
        if not missing:
            return False
        return self.queue.enqueue(flight.fr24_id, priority=priority, now=self.clock())

    def enqueue_active_flights(self, flights, *, priority: int = 0) -> int:
        return sum(1 for flight in flights if self.enqueue_if_needed(flight, priority=priority))

    def _retry_at(self, now: datetime, attempts: int) -> datetime:
        delay = min(1800.0, self.retry_delay_seconds * (2 ** min(max(attempts - 1, 0), 5)))
        return now + timedelta(seconds=delay)

    def _publish(self, event_type: str, fr24_id: str, now: datetime, **payload) -> None:
        self.event_bus.publish(DomainEvent(
            event_type,
            entity_id=fr24_id,
            payload=payload,
            event_time=now,
        ))

    def run_once(self) -> EnrichmentCycleResult | None:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Enrichment clock must return timezone-aware datetime")
        now = now.astimezone(timezone.utc)
        job = self.queue.claim_next(now)
        if job is None:
            return None

        try:
            result = self.executor.fetch(int(job.fr24_id), verbose=True)
        except FlightNotFoundError as exc:
            self.queue.complete(job.fr24_id, result="not_found", now=now, error=str(exc))
            self._publish("FlightDetailsNotFound", job.fr24_id, now, message=str(exc))
            return EnrichmentCycleResult(job.fr24_id, "not_found", error=str(exc))
        except FlightDetailsGrpcError as exc:
            if exc.status in (4, 8, 13, 14):
                retry_at = self._retry_at(now, job.attempts)
                self.queue.retry(
                    job.fr24_id, next_attempt_at=retry_at, error=str(exc),
                )
                self._publish(
                    "FlightDetailsRetryScheduled", job.fr24_id, now,
                    grpc_status=exc.status, next_attempt_at=retry_at.isoformat(),
                )
                return EnrichmentCycleResult(job.fr24_id, "retry", error=str(exc))
            self.queue.complete(job.fr24_id, result="error", now=now, error=str(exc))
            self._publish("FlightDetailsFailed", job.fr24_id, now, error=str(exc))
            return EnrichmentCycleResult(job.fr24_id, "error", error=str(exc))
        except FlightDetailsRequestError as exc:
            if exc.retryable:
                retry_at = self._retry_at(now, job.attempts)
                self.queue.retry(job.fr24_id, next_attempt_at=retry_at, error=str(exc))
                self._publish(
                    "FlightDetailsRetryScheduled", job.fr24_id, now,
                    next_attempt_at=retry_at.isoformat(), error=str(exc),
                )
                return EnrichmentCycleResult(job.fr24_id, "retry", error=str(exc))
            self.queue.complete(job.fr24_id, result="error", now=now, error=str(exc))
            self._publish("FlightDetailsFailed", job.fr24_id, now, error=str(exc))
            return EnrichmentCycleResult(job.fr24_id, "error", error=str(exc))
        except FlightDetailsError as exc:
            self.queue.complete(job.fr24_id, result="error", now=now, error=str(exc))
            self._publish("FlightDetailsFailed", job.fr24_id, now, error=str(exc))
            return EnrichmentCycleResult(job.fr24_id, "error", error=str(exc))
        except Exception as exc:
            self.queue.complete(job.fr24_id, result="error", now=now, error=str(exc))
            self._publish(
                "FlightDetailsFailed", job.fr24_id, now,
                error_type=type(exc).__name__, error=str(exc),
            )
            return EnrichmentCycleResult(job.fr24_id, "error", error=str(exc))

        try:
            flight = self.flight_repository.get_optional(job.fr24_id)
            if flight is None:
                flight = Flight(job.fr24_id)

            aircraft = None
            if result.icao_hex is not None:
                if flight.aircraft_icao24 in (None, result.icao_hex):
                    aircraft = self.aircraft_repository.get_optional(result.icao_hex)
            elif flight.aircraft_icao24 is not None:
                aircraft = self.aircraft_repository.get_optional(flight.aircraft_icao24)

            observation = apply_flight_details(flight, aircraft, result)
            if observation.aircraft is not None:
                if observation.flight.aircraft_icao24 == observation.aircraft.icao24:
                    self.archive_writer.save_aircraft(observation.aircraft).result()
            self.archive_writer.save_flight(observation.flight).result()
            written = 0
            for point in observation.track_points:
                if self.archive_writer.append_track(point).result():
                    written += 1
        except Exception as exc:
            retry_at = self._retry_at(now, job.attempts)
            self.queue.retry(
                job.fr24_id,
                next_attempt_at=retry_at,
                error=f"Archive/apply failure: {type(exc).__name__}: {exc}",
            )
            self._publish(
                "FlightDetailsArchiveFailed", job.fr24_id, now,
                error_type=type(exc).__name__, error=str(exc),
                next_attempt_at=retry_at.isoformat(),
            )
            return EnrichmentCycleResult(
                job.fr24_id, "retry", error=f"{type(exc).__name__}: {exc}",
            )

        self.queue.complete(job.fr24_id, result="success", now=now)
        if observation.conflicts:
            self._publish(
                "FlightDetailsIdentityConflict", job.fr24_id, now,
                conflicts=list(observation.conflicts),
            )
        self._publish(
            "FlightDetailsEnriched", job.fr24_id, now,
            icao24=observation.flight.aircraft_icao24,
            identity_linked=observation.identity_linked,
            track_points_written=written,
        )
        return EnrichmentCycleResult(
            job.fr24_id,
            "success",
            identity_linked=observation.identity_linked,
            track_points_written=written,
        )
