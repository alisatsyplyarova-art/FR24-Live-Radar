"""Bounded background writer for file-backed archive repositories."""
from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass
import queue
import threading
from typing import Any, Callable


class ArchiveBackpressureError(RuntimeError):
    """Raised when the bounded archive queue cannot accept more work."""


class ArchiveWriterClosedError(RuntimeError):
    pass


@dataclass(frozen=True)
class _WriteTask:
    future: Future
    operation: Callable[..., Any]
    args: tuple[Any, ...]


_STOP = object()


class ArchiveWriter:
    """Serialize archive writes on one worker and expose completion Futures.

    Queue capacity is bounded. Producers never silently drop writes: a full
    queue raises ArchiveBackpressureError unless an explicit wait is supplied.
    """

    def __init__(
        self,
        aircraft_repository: Any,
        flight_repository: Any,
        track_repository: Any,
        *,
        max_queue_size: int = 500,
    ) -> None:
        if max_queue_size < 1:
            raise ValueError("max_queue_size must be positive")
        self._aircraft = aircraft_repository
        self._flight = flight_repository
        self._track = track_repository
        self._queue: queue.Queue[_WriteTask | object] = queue.Queue(maxsize=max_queue_size)
        self._lock = threading.RLock()
        self._accepting = True
        self._worker = threading.Thread(
            target=self._run,
            name="FR24-ArchiveWriter",
            daemon=True,
        )
        self._worker.start()

    def _submit(
        self,
        operation: Callable[..., Any],
        *args: Any,
        enqueue_timeout: float = 0,
    ) -> Future:
        future: Future = Future()
        task = _WriteTask(future, operation, args)
        with self._lock:
            if not self._accepting:
                raise ArchiveWriterClosedError("ArchiveWriter is closing or closed")
            try:
                if enqueue_timeout is None:
                    self._queue.put(task)
                elif enqueue_timeout <= 0:
                    self._queue.put_nowait(task)
                else:
                    self._queue.put(task, timeout=enqueue_timeout)
            except queue.Full as exc:
                raise ArchiveBackpressureError(
                    "Archive write queue is full; caller must apply backpressure"
                ) from exc
        return future

    def save_aircraft(self, aircraft: Any, *, enqueue_timeout: float = 0) -> Future:
        return self._submit(self._aircraft.save, aircraft, enqueue_timeout=enqueue_timeout)

    def save_flight(self, flight: Any, *, enqueue_timeout: float = 0) -> Future:
        return self._submit(self._flight.save, flight, enqueue_timeout=enqueue_timeout)

    def append_track(self, point: Any, *, enqueue_timeout: float = 0) -> Future:
        return self._submit(self._track.append, point, enqueue_timeout=enqueue_timeout)

    def flush(self, timeout: float | None = None) -> None:
        barrier = self._submit(lambda: None, enqueue_timeout=timeout)
        barrier.result(timeout=timeout)

    @contextmanager
    def snapshot_lock(self, timeout: float | None = None):
        """Pause new submissions and drain queued writes for a consistent file snapshot."""
        with self._lock:
            if not self._accepting:
                raise ArchiveWriterClosedError("ArchiveWriter is closing or closed")
            self.flush(timeout=timeout)
            yield

    def close(self, *, wait: bool = True, timeout: float | None = None) -> None:
        with self._lock:
            if self._accepting:
                self._accepting = False
                if timeout is None:
                    self._queue.put(_STOP)
                elif timeout <= 0:
                    try:
                        self._queue.put_nowait(_STOP)
                    except queue.Full as exc:
                        self._accepting = True
                        raise ArchiveBackpressureError(
                            "Cannot stop ArchiveWriter while its queue is full"
                        ) from exc
                else:
                    try:
                        self._queue.put(_STOP, timeout=timeout)
                    except queue.Full as exc:
                        self._accepting = True
                        raise ArchiveBackpressureError(
                            "Timed out waiting to stop ArchiveWriter"
                        ) from exc
        if wait:
            self._worker.join(timeout=timeout)
            if self._worker.is_alive():
                raise TimeoutError("ArchiveWriter did not stop before timeout")

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is _STOP:
                    return
                assert isinstance(item, _WriteTask)
                if item.future.set_running_or_notify_cancel():
                    try:
                        item.future.set_result(item.operation(*item.args))
                    except Exception as exc:
                        item.future.set_exception(exc)
            finally:
                self._queue.task_done()

    def __enter__(self) -> "ArchiveWriter":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
