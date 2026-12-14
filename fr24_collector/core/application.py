"""Coordinated lifecycle for the long-running Collector worker services."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import logging
import math
import threading
import time
from typing import Any, Iterable

from .diagnostics import redact_sensitive_text
from .events import DomainEvent, EventBus


logger = logging.getLogger("fr24_collector.core.application")


class ApplicationState(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    ERROR = "error"


@dataclass(frozen=True)
class WorkerSnapshot:
    name: str
    alive: bool
    cycle_count: int
    last_cycle_at: datetime | None
    last_error: str | None


class ApplicationCore:
    """Own worker threads and graceful stop; service objects remain injectable."""

    def __init__(
        self,
        *,
        livefeed_service: Any | None = None,
        enrichment_service: Any | None = None,
        maintenance_service: Any | None = None,
        event_bus: EventBus | None = None,
        closeables: Iterable[Any] = (),
        livefeed_idle_seconds: float = 0.5,
        enrichment_idle_seconds: float = 0.5,
        maintenance_idle_seconds: float = 3600.0,
        error_backoff_seconds: float = 5.0,
    ) -> None:
        if livefeed_service is None and enrichment_service is None and maintenance_service is None:
            raise ValueError("At least one worker service is required")
        intervals = (livefeed_idle_seconds, enrichment_idle_seconds, maintenance_idle_seconds, error_backoff_seconds)
        if any(not math.isfinite(value) or value <= 0 for value in intervals):
            raise ValueError("Worker intervals must be finite and positive")
        self.livefeed_service = livefeed_service
        self.enrichment_service = enrichment_service
        self.maintenance_service = maintenance_service
        self.event_bus = event_bus or EventBus()
        self.closeables = tuple(closeables)
        self._closeables_closed = False
        self.livefeed_idle_seconds = livefeed_idle_seconds
        self.enrichment_idle_seconds = enrichment_idle_seconds
        self.maintenance_idle_seconds = maintenance_idle_seconds
        self.error_backoff_seconds = error_backoff_seconds
        self._state = ApplicationState.STOPPED
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._threads: dict[str, threading.Thread] = {}
        self._stats: dict[str, dict[str, Any]] = {}

    @property
    def state(self) -> ApplicationState:
        with self._lock:
            return self._state

    @property
    def can_start(self) -> bool:
        with self._lock:
            return (
                self._state not in {ApplicationState.STARTING, ApplicationState.RUNNING, ApplicationState.STOPPING}
                and (not self.closeables or not self._closeables_closed)
            )

    def worker_status(self) -> tuple[WorkerSnapshot, ...]:
        with self._lock:
            return tuple(
                WorkerSnapshot(
                    name=name,
                    alive=thread.is_alive(),
                    cycle_count=stats["cycle_count"],
                    last_cycle_at=stats["last_cycle_at"],
                    last_error=stats["last_error"],
                )
                for name, thread in self._threads.items()
                for stats in (self._stats[name],)
            )

    def _publish_state(self, state: ApplicationState) -> None:
        self.event_bus.publish(DomainEvent(
            "ApplicationStateChanged",
            payload={"state": state.value},
        ))

    def start(self) -> None:
        with self._lock:
            if self._state in {ApplicationState.STARTING, ApplicationState.RUNNING}:
                return
            if self._state is ApplicationState.STOPPING:
                raise RuntimeError("Application workers are still stopping")
            if self.closeables and self._closeables_closed:
                raise RuntimeError("Application resources are closed; create a new ApplicationCore")
            self._state = ApplicationState.STARTING
            self._stop_event = threading.Event()
            services = []
            if self.livefeed_service is not None:
                services.append(("livefeed", self.livefeed_service, self.livefeed_idle_seconds))
            if self.enrichment_service is not None:
                services.append(("enrichment", self.enrichment_service, self.enrichment_idle_seconds))
            if self.maintenance_service is not None:
                services.append(("maintenance", self.maintenance_service, self.maintenance_idle_seconds))
            self._threads = {}
            self._stats = {}
            for name, service, idle_seconds in services:
                self._stats[name] = {
                    "cycle_count": 0,
                    "last_cycle_at": None,
                    "last_error": None,
                }
                thread = threading.Thread(
                    target=self._worker_loop,
                    args=(name, service, idle_seconds),
                    name=f"FR24-{name}-worker",
                    daemon=False,
                )
                self._threads[name] = thread
                thread.start()
            self._state = ApplicationState.RUNNING
        self._publish_state(ApplicationState.RUNNING)

    def _worker_loop(self, name: str, service: Any, idle_seconds: float) -> None:
        while not self._stop_event.is_set():
            try:
                result = service.run_once()
                moment = datetime.now(timezone.utc)
                with self._lock:
                    stats = self._stats[name]
                    stats["cycle_count"] += 1
                    stats["last_cycle_at"] = moment
                    stats["last_error"] = None
                should_backoff = (
                    bool(getattr(result, "archive_failures", ()))
                    or bool(getattr(result, "errors", ()))
                    or getattr(result, "outcome", None) in {"retry", "error"}
                )
                wait_seconds = self.error_backoff_seconds if should_backoff or result is None else 0.0
                if wait_seconds:
                    self._stop_event.wait(wait_seconds if result is not None else idle_seconds)
            except Exception as exc:
                message = redact_sensitive_text(f"{type(exc).__name__}: {exc}")
                logger.exception("Worker %s cycle failed", name)
                with self._lock:
                    self._stats[name]["last_error"] = message
                    self._stats[name]["last_cycle_at"] = datetime.now(timezone.utc)
                self.event_bus.publish(DomainEvent(
                    "WorkerError",
                    entity_id=name,
                    payload={"worker": name, "error": message},
                ))
                self._stop_event.wait(self.error_backoff_seconds)

    def stop(self, *, timeout: float | None = None) -> bool:
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError("timeout must be finite and non-negative")
        with self._lock:
            if self._state is ApplicationState.STOPPED and (
                not self.closeables or self._closeables_closed
            ):
                return True
            self._state = ApplicationState.STOPPING
            self._stop_event.set()
            threads = tuple(self._threads.values())
        self._publish_state(ApplicationState.STOPPING)

        deadline = None if timeout is None else time.monotonic() + timeout
        for thread in threads:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)
        stopped = all(not thread.is_alive() for thread in threads)
        if not stopped:
            with self._lock:
                self._state = ApplicationState.STOPPING
            return False

        close_error = None
        with self._lock:
            if not self._closeables_closed:
                for resource in self.closeables:
                    close = getattr(resource, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception as exc:
                            close_error = exc
                            break
                self._closeables_closed = close_error is None
            self._state = ApplicationState.ERROR if close_error else ApplicationState.STOPPED
        if close_error is not None:
            logger.error("Application resource shutdown failed: %s", redact_sensitive_text(str(close_error)))
            self.event_bus.publish(DomainEvent(
                "ApplicationShutdownError",
                payload={"error_type": type(close_error).__name__, "message": str(close_error)},
            ))
            self._publish_state(ApplicationState.ERROR)
            return False
        self._publish_state(ApplicationState.STOPPED)
        return True
