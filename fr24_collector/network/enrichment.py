"""Bounded FlightDetails queue with optional crash-safe JSON persistence."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import heapq
import itertools
import math
import threading
from typing import Any, Protocol


class EnrichmentStateStore(Protocol):
    def load(self) -> dict[str, Any] | None: ...
    def save(self, state: dict[str, Any]) -> None: ...


@dataclass
class EnrichmentJob:
    fr24_id: str
    priority: int
    created_at: datetime
    attempts: int = 0
    state: str = "pending"
    next_attempt_at: datetime | None = None
    last_error: str | None = None


def _aware_datetime(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Persisted enrichment timestamps must be timezone-aware")
    return parsed.astimezone(timezone.utc)


class EnrichmentQueue:
    """Deduplicated, prioritized queue with bounded concurrency and TTL.

    If a state store is supplied, pending work and result TTLs survive restart.
    Jobs marked running at shutdown/restart are restored as pending, because
    an interrupted request has no confirmed completion result.
    """

    def __init__(
        self,
        *,
        max_pending: int = 1000,
        max_concurrency: int = 1,
        success_ttl_seconds: float = 21600,
        not_found_ttl_seconds: float = 300,
        error_ttl_seconds: float = 60,
        state_store: EnrichmentStateStore | None = None,
    ) -> None:
        if max_pending < 1 or max_concurrency < 1:
            raise ValueError("Queue and concurrency limits must be positive")
        ttls = (success_ttl_seconds, not_found_ttl_seconds, error_ttl_seconds)
        if any(not math.isfinite(value) or value < 0 for value in ttls):
            raise ValueError("Enrichment TTL values must be finite and non-negative")
        self.max_pending = max_pending
        self.max_concurrency = max_concurrency
        self.success_ttl = success_ttl_seconds
        self.not_found_ttl = not_found_ttl_seconds
        self.error_ttl = error_ttl_seconds
        self.state_store = state_store
        self._pending: list[tuple[int, int, str, int]] = []
        self._jobs: dict[str, EnrichmentJob] = {}
        self._cache_until: dict[str, datetime] = {}
        self._running: set[str] = set()
        self._sequence = itertools.count()
        self._lock = threading.RLock()
        self._restore_state()

    def _restore_state(self) -> None:
        if self.state_store is None:
            return
        state = self.state_store.load()
        if state is None:
            return
        for raw in state["jobs"]:
            identifier = str(raw["fr24_id"]).strip()
            if not identifier or identifier in self._jobs:
                raise ValueError("Invalid or duplicate FR24 ID in persisted enrichment queue")
            status = str(raw.get("state", "pending"))
            if status == "running":
                status = "pending"
            if status not in {"pending", "success", "not_found", "error"}:
                raise ValueError(f"Invalid persisted enrichment job state: {status}")
            created_at = _aware_datetime(raw.get("created_at"))
            if created_at is None:
                raise ValueError(f"Missing created_at for persisted enrichment job {identifier}")
            attempts = int(raw.get("attempts", 0))
            if attempts < 0:
                raise ValueError(f"Negative attempt count for persisted enrichment job {identifier}")
            job = EnrichmentJob(
                fr24_id=identifier,
                priority=int(raw.get("priority", 0)),
                created_at=created_at,
                attempts=attempts,
                state=status,
                next_attempt_at=_aware_datetime(raw.get("next_attempt_at")),
                last_error=raw.get("last_error"),
            )
            self._jobs[identifier] = job
            if status == "pending":
                heapq.heappush(
                    self._pending,
                    (-job.priority, next(self._sequence), identifier, job.priority),
                )
        if len(self._pending) > self.max_pending:
            raise ValueError("Persisted pending jobs exceed configured max_pending")
        for identifier, expiry in state["cache_until"].items():
            parsed_expiry = _aware_datetime(expiry)
            if parsed_expiry is None:
                raise ValueError(f"Missing cache expiry for persisted FR24 ID {identifier}")
            self._cache_until[str(identifier)] = parsed_expiry

    def _snapshot(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "jobs": [
                {
                    "fr24_id": job.fr24_id,
                    "priority": job.priority,
                    "created_at": job.created_at.isoformat(),
                    "attempts": job.attempts,
                    "state": job.state,
                    "next_attempt_at": job.next_attempt_at.isoformat() if job.next_attempt_at else None,
                    "last_error": job.last_error,
                }
                for job in self._jobs.values()
            ],
            "cache_until": {
                identifier: expiry.isoformat()
                for identifier, expiry in self._cache_until.items()
            },
        }

    def _persist_locked(self) -> None:
        if self.state_store is not None:
            self.state_store.save(self._snapshot())

    def _rebuild_pending_heap(self) -> None:
        self._pending.clear()
        for job in self._jobs.values():
            if job.state == "pending":
                heapq.heappush(
                    self._pending,
                    (-job.priority, next(self._sequence), job.fr24_id, job.priority),
                )

    def enqueue(self, fr24_id: str, *, priority: int = 0, now: datetime | None = None) -> bool:
        identifier = str(fr24_id).strip()
        if not identifier:
            raise ValueError("FR24 ID must not be empty")
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        moment = moment.astimezone(timezone.utc)
        priority = int(priority)
        with self._lock:
            expiry = self._cache_until.get(identifier)
            if expiry and expiry > moment:
                return False
            existing = self._jobs.get(identifier)
            if existing and existing.state in {"pending", "running"}:
                if priority > existing.priority and existing.state == "pending":
                    previous_priority = existing.priority
                    existing.priority = priority
                    heapq.heappush(self._pending, (-priority, next(self._sequence), identifier, priority))
                    try:
                        self._persist_locked()
                    except Exception:
                        existing.priority = previous_priority
                        self._rebuild_pending_heap()
                        raise
                return False
            pending_count = sum(1 for item in self._jobs.values() if item.state == "pending")
            if pending_count >= self.max_pending:
                raise OverflowError("FlightDetails enrichment queue is full")
            job = EnrichmentJob(identifier, priority, moment, next_attempt_at=moment)
            previous = self._jobs.get(identifier)
            self._jobs[identifier] = job
            try:
                self._persist_locked()
            except Exception:
                if previous is None:
                    self._jobs.pop(identifier, None)
                else:
                    self._jobs[identifier] = previous
                raise
            heapq.heappush(self._pending, (-job.priority, next(self._sequence), identifier, job.priority))
            return True

    def claim_next(self, now: datetime | None = None) -> EnrichmentJob | None:
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        moment = moment.astimezone(timezone.utc)
        with self._lock:
            if len(self._running) >= self.max_concurrency:
                return None
            deferred: list[tuple[int, int, str, int]] = []
            selected: EnrichmentJob | None = None
            while self._pending:
                entry = heapq.heappop(self._pending)
                _, _, identifier, queued_priority = entry
                job = self._jobs.get(identifier)
                if job is None or job.state != "pending" or queued_priority != job.priority:
                    continue
                if job.next_attempt_at and job.next_attempt_at > moment:
                    deferred.append(entry)
                    continue
                selected = job
                break
            for entry in deferred:
                heapq.heappush(self._pending, entry)
            if selected is None:
                return None
            selected.state = "running"
            selected.attempts += 1
            self._running.add(selected.fr24_id)
            try:
                self._persist_locked()
            except Exception:
                selected.state = "pending"
                selected.attempts -= 1
                self._running.discard(selected.fr24_id)
                self._rebuild_pending_heap()
                raise
            return selected

    def retry(
        self,
        fr24_id: str,
        *,
        next_attempt_at: datetime,
        error: str,
    ) -> None:
        moment = _aware_datetime(next_attempt_at)
        if moment is None:
            raise ValueError("next_attempt_at is required")
        identifier = str(fr24_id).strip()
        with self._lock:
            job = self._jobs.get(identifier)
            if job is None or job.state != "running":
                raise KeyError(f"No running enrichment job for {identifier}")
            job.state = "pending"
            job.next_attempt_at = moment
            job.last_error = str(error)
            self._running.discard(identifier)
            heapq.heappush(self._pending, (-job.priority, next(self._sequence), identifier, job.priority))
            try:
                self._persist_locked()
            except Exception:
                job.state = "running"
                self._running.add(identifier)
                self._rebuild_pending_heap()
                raise

    def complete(self, fr24_id: str, *, result: str, now: datetime | None = None, error: str | None = None) -> None:
        if result not in {"success", "not_found", "error"}:
            raise ValueError("result must be success, not_found or error")
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        moment = moment.astimezone(timezone.utc)
        with self._lock:
            identifier = str(fr24_id).strip()
            job = self._jobs.get(identifier)
            if job is None or job.state != "running":
                raise KeyError(f"No running enrichment job for {identifier}")
            previous_state, previous_error = job.state, job.last_error
            previous_expiry = self._cache_until.get(identifier)
            self._running.discard(identifier)
            job.state = result
            job.last_error = error
            ttl = self.success_ttl if result == "success" else self.not_found_ttl if result == "not_found" else self.error_ttl
            self._cache_until[identifier] = moment + timedelta(seconds=ttl)
            try:
                self._persist_locked()
            except Exception:
                job.state, job.last_error = previous_state, previous_error
                self._running.add(identifier)
                if previous_expiry is None:
                    self._cache_until.pop(identifier, None)
                else:
                    self._cache_until[identifier] = previous_expiry
                raise

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "pending": sum(1 for job in self._jobs.values() if job.state == "pending"),
                "running": len(self._running),
                "completed": sum(1 for job in self._jobs.values() if job.state == "success"),
                "not_found": sum(1 for job in self._jobs.values() if job.state == "not_found"),
                "failed": sum(1 for job in self._jobs.values() if job.state == "error"),
            }
