"""Read-only HTTP JSON API for the FR24 Collector archive."""
from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
import ipaddress
import json
import logging
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import threading
from typing import Any, Callable
from urllib.parse import unquote, urlsplit


logger = logging.getLogger("fr24_collector.api")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if is_dataclass(value):
        return {item.name: _json_value(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_json_value(item) for item in value]
        return sorted(items, key=str) if isinstance(value, (set, frozenset)) else items
    return str(value)


class CollectorApiServer:
    """Small read-only API; it never performs upstream FR24 requests."""

    def __init__(
        self,
        *,
        flight_repository,
        aircraft_repository,
        host: str = "0.0.0.0",
        port: int = 8767,
        state_provider: Callable[[], str] | None = None,
    ) -> None:
        if not isinstance(host, str) or not host.strip():
            raise ValueError("API host must be a non-empty string")
        if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
            raise ValueError("API port must be between 0 and 65535")
        self.flight_repository = flight_repository
        self.aircraft_repository = aircraft_repository
        self.host = host.strip()
        self.port = port
        self.state_provider = state_provider or (lambda: "unknown")
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def bound_port(self) -> int:
        with self._lock:
            return int(self._server.server_address[1]) if self._server else self.port

    def urls(self) -> list[str]:
        port = self.bound_port
        addresses = {"127.0.0.1"}
        try:
            for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                address = result[4][0]
                if not ipaddress.ip_address(address).is_loopback:
                    addresses.add(address)
        except OSError:
            pass
        return [f"http://{address}:{port}" for address in sorted(addresses)]

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            owner = self

            class Handler(BaseHTTPRequestHandler):
                server_version = "FR24CollectorAPI/1.0"

                def log_message(self, format_string: str, *args) -> None:
                    logger.info("API %s - %s", self.address_string(), format_string % args)

                def _send(self, status: int, payload: dict[str, Any]) -> None:
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.end_headers()
                    self.wfile.write(body)

                def do_OPTIONS(self) -> None:
                    self._send(200, {"ok": True})

                def do_GET(self) -> None:
                    parsed = urlsplit(self.path)
                    path = parsed.path.rstrip("/") or "/"
                    try:
                        if path == "/":
                            self._send(200, {
                                "service": "FR24 Collector API",
                                "api_version": 1,
                                "endpoints": [
                                    "/health", "/api/v1/status", "/api/v1/flights",
                                    "/api/v1/flights/{fr24_id}", "/api/v1/aircraft",
                                    "/api/v1/aircraft/{icao24}",
                                ],
                            })
                            return
                        if path == "/health":
                            self._send(200, {"ok": True, "service": "fr24-collector", "api_version": 1})
                            return
                        if path == "/api/v1/status":
                            self._send(200, {
                                "ok": True,
                                "collector_state": str(owner.state_provider()),
                                "flight_count": len(owner.flight_repository.list_all()),
                                "aircraft_count": len(owner.aircraft_repository.list_all()),
                            })
                            return
                        if path == "/api/v1/flights":
                            flights = owner.flight_repository.list_all()
                            flights.sort(key=lambda item: item.last_seen or item.first_seen, reverse=True)
                            self._send(200, {
                                "count": len(flights),
                                "items": [_json_value(item) for item in flights],
                            })
                            return
                        if path.startswith("/api/v1/flights/"):
                            identifier = unquote(path.rsplit("/", 1)[-1])
                            if not _IDENTIFIER_RE.fullmatch(identifier):
                                self._send(400, {"error": "invalid_fr24_id"})
                                return
                            flight = owner.flight_repository.get_optional(identifier)
                            if flight is None:
                                self._send(404, {"error": "flight_not_found", "fr24_id": identifier})
                                return
                            self._send(200, _json_value(flight))
                            return
                        if path == "/api/v1/aircraft":
                            aircraft = owner.aircraft_repository.list_all()
                            aircraft.sort(key=lambda item: item.icao24)
                            self._send(200, {
                                "count": len(aircraft),
                                "items": [_json_value(item) for item in aircraft],
                            })
                            return
                        if path.startswith("/api/v1/aircraft/"):
                            identifier = unquote(path.rsplit("/", 1)[-1]).upper()
                            if not re.fullmatch(r"[0-9A-F]{6}", identifier):
                                self._send(400, {"error": "invalid_icao24"})
                                return
                            item = owner.aircraft_repository.get_optional(identifier)
                            if item is None:
                                self._send(404, {"error": "aircraft_not_found", "icao24": identifier})
                                return
                            self._send(200, _json_value(item))
                            return
                        self._send(404, {"error": "endpoint_not_found"})
                    except (OSError, ValueError, TypeError) as exc:
                        logger.exception("Collector API request failed")
                        self._send(500, {"error": "internal_error", "message": str(exc)[:300]})

            server = ThreadingHTTPServer((self.host, self.port), Handler)
            server.daemon_threads = True
            server.allow_reuse_address = True
            self._server = server
            self._thread = threading.Thread(
                target=server.serve_forever,
                name="FR24-collector-api",
                daemon=True,
            )
            self._thread.start()
            logger.info("Collector API listening on %s:%s", self.host, self.bound_port)

    def close(self) -> None:
        with self._lock:
            server, thread = self._server, self._thread
            self._server = None
            self._thread = None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        logger.info("Collector API stopped")
