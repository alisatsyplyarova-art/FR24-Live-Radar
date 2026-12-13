"""Small thread-safe application event bus."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import itertools
import threading
from typing import Any, Callable


@dataclass(frozen=True)
class DomainEvent:
    event_type: str
    entity_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: int = field(default_factory=lambda: next(_EVENT_IDS))
    event_time: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if not self.event_type.strip():
            raise ValueError("event_type must not be empty")
        if self.event_time.tzinfo is None or self.event_time.utcoffset() is None:
            raise ValueError("event_time must be timezone-aware")


_EVENT_IDS = itertools.count(1)


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[DomainEvent], None]]] = {}
        self._lock = threading.RLock()

    def subscribe(self, event_type: str, callback: Callable[[DomainEvent], None]) -> Callable[[], None]:
        if not event_type.strip() or not callable(callback):
            raise ValueError("A non-empty event type and callable callback are required")
        with self._lock:
            self._subscribers.setdefault(event_type, []).append(callback)

        def unsubscribe() -> None:
            with self._lock:
                callbacks = self._subscribers.get(event_type, [])
                if callback in callbacks:
                    callbacks.remove(callback)
                if not callbacks:
                    self._subscribers.pop(event_type, None)

        return unsubscribe

    def publish(self, event: DomainEvent) -> list[Exception]:
        with self._lock:
            callbacks = tuple(self._subscribers.get(event.event_type, ())) + tuple(
                self._subscribers.get("*", ())
            )
        errors: list[Exception] = []
        for callback in callbacks:
            try:
                callback(event)
            except Exception as exc:
                errors.append(exc)
        return errors
