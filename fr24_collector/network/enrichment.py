"""Bounded in-memory FlightDetails enrichment queue.

Persistent queue state is intentionally a later archive integration step.
This module provides deduplication, priority, TTL and bounded concurrency.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import heapq
import itertools
import math
import threading


@dataclass
class EnrichmentJob:
    fr24_id: str
    priority: int
    created_at: datetime
    attempts: int = 0
    state: str = "pending"
    next_attempt_at: datetime | None = None
    last_error: str | None = None


class EnrichmentQueue:
    def __init__(
        self,
        *,
        max_pending: int = 1000,
        max_concurrency: int = 1,
        success_ttl_seconds: float = 21600,
        not_found_ttl_seconds: float = 300,
        error_ttl_seconds: float = 60,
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
        self._pending: list[tuple[int, int, str, int]] = []
        self._jobs: dict[str, EnrichmentJob] = {}
        self._cache_until: dict[str, datetime] = {}
        self._running: set[str] = set()
        self._sequence = itertools.count()
        self._lock = threading.RLock()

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
                    existing.priority = priority
                    heapq.heappush(self._pending, (-priority, next(self._sequence), identifier, priority))
                return False
            pending_count = sum(1 for item in self._jobs.values() if item.state == "pending")
            if pending_count >= self.max_pending:
                raise OverflowError("FlightDetails enrichment queue is full")
            job = EnrichmentJob(identifier, priority, moment, next_attempt_at=moment)
            self._jobs[identifier] = job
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
            selected = None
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
            if selected is not None:
                selected.state = "running"
                selected.attempts += 1
                self._running.add(selected.fr24_id)
                return selected
            return None
                job.state = "running"
                job.attempts += 1
                self._running.add(identifier)
                return job
            return None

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
            self._running.discard(identifier)
            job.state = result
            job.last_error = error
            ttl = self.success_ttl if result == "success" else self.not_found_ttl if result == "not_found" else self.error_ttl
            self._cache_until[identifier] = moment + timedelta(seconds=ttl)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "pending": sum(1 for job in self._jobs.values() if job.state == "pending"),
                "running": len(self._running),
                "completed": sum(1 for job in self._jobs.values() if job.state == "success"),
                "not_found": sum(1 for job in self._jobs.values() if job.state == "not_found"),
                "failed": sum(1 for job in self._jobs.values() if job.state == "error"),
            }
