"""Connection state model independent from Flight lifecycle."""
from __future__ import annotations

from enum import Enum


class ConnectionState(str, Enum):
    STOPPED = "stopped"
    CONNECTING = "connecting"
    ONLINE = "online"
    RECONNECTING = "reconnecting"
    ERROR = "error"


class ConnectionMonitor:
    _allowed = {
        ConnectionState.STOPPED: {ConnectionState.CONNECTING},
        ConnectionState.CONNECTING: {ConnectionState.ONLINE, ConnectionState.RECONNECTING, ConnectionState.ERROR, ConnectionState.STOPPED},
        ConnectionState.ONLINE: {ConnectionState.RECONNECTING, ConnectionState.ERROR, ConnectionState.STOPPED},
        ConnectionState.RECONNECTING: {ConnectionState.ONLINE, ConnectionState.ERROR, ConnectionState.STOPPED},
        ConnectionState.ERROR: {ConnectionState.CONNECTING, ConnectionState.STOPPED},
    }

    def __init__(self) -> None:
        self.state = ConnectionState.STOPPED
        self.last_error: str | None = None
        self.consecutive_failures = 0

    def transition(self, target: ConnectionState, error: str | None = None) -> None:
        if target == self.state:
            return
        if target not in self._allowed[self.state]:
            raise ValueError(f"Illegal connection transition: {self.state.value} -> {target.value}")
        self.state = target
        if target is ConnectionState.ONLINE:
            self.last_error = None
            self.consecutive_failures = 0
        elif target is ConnectionState.ERROR:
            self.last_error = error or "unspecified connection error"
            self.consecutive_failures += 1

    def record_failure(self, error: str) -> None:
        self.last_error = error
        self.consecutive_failures += 1
        if self.state is ConnectionState.ONLINE:
            self.transition(ConnectionState.RECONNECTING, error)
