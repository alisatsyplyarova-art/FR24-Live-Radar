"""Read-only HTTP JSON API for the FR24 Collector archive."""
from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import fields, is_dataclass
from enum import Enum
import ipaddress
import json
import logging
import math
import re
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
from typing import Any, Callable
from urllib.parse import unquote, urlsplit


logger = logging.getLogger("fr24_collector.api")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_V2_ROUTE = re.compile(
    r"^/v2/lat/(-?\d+(?:\.\d+)?)/lon/(-?\d+(?:\.\d+)?)/dist/(-?\d+(?:\.\d+)?)$"
)
_EARTH_RADIUS_NM = 3440.065
_API_MAX_RADIUS_NM = 500.0
_API_MAX_AGE_SECONDS = 120.0


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime,)):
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


def _field_value(entity: Any, name: str) -> Any:
    wrapped = getattr(entity, name, None)
    return getattr(wrapped, "value", None) if wrapped is not None else None


def _distance_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians((lon2 - lon1 + 180.0) % 360.0 - 180.0)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * _EARTH_RADIUS_NM * math.asin(min(1.0, math.sqrt(a)))


class CollectorApiServer:
    """Read-only HTTP API with the ESP32-compatible /v2 route."""

    def __init__(
        self,
        *,
        flight_repository,
        aircraft_repository,
        host: str = "0.0.0.0",
        port: int = 8767,
        state_provider: Callable[[], str] | None = None,
        area_request_callback: Callable[[float, float, float], None] | None = None,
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
        self.area_request_callback = area_request_callback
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
        if self.host not in {"0.0.0.0", "::"}:
            addresses = {self.host}
        else:
            addresses = {"127.0.0.1"}
            try:
                for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                    address = result[4][0]
                    if not ipaddress.ip_address(address).is_loopback:
                        addresses.add(address)
            except OSError:
                pass
            try:
                # UDP connect selects the LAN interface without sending a packet.
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.connect(("192.0.2.1", 80))
                    address = probe.getsockname()[0]
                    if address and not ipaddress.ip_address(address).is_loopback:
                        addresses.add(address)
            except OSError:
                pass
        return [f"http://{address}:{port}" for address in sorted(addresses)]

    def _current_flights(self, now: float) -> list[tuple[Any, dict[str, Any]]]:
        current = []
        for flight in self.flight_repository.list_all():
            status = getattr(flight.status, "value", str(flight.status))
            if status not in {"new", "active", "stale"}:
                continue
            latitude = _field_value(flight, "latitude")
            longitude = _field_value(flight, "longitude")
            if latitude is None or longitude is None:
                continue
            try:
                latitude, longitude = float(latitude), float(longitude)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(latitude) or not math.isfinite(longitude):
                continue
            if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
                continue
            last_seen = flight.last_seen or flight.last_position_time
            if last_seen is None:
                continue
            age = now - last_seen.timestamp()
            if age < -30 or age > _API_MAX_AGE_SECONDS:
                continue
            last_position = flight.last_position_time or last_seen
            seen_pos = max(0.0, now - last_position.timestamp())
            if seen_pos > _API_MAX_AGE_SECONDS:
                continue
            record = {
                "fr24_id": str(flight.fr24_id),
                "lat": latitude,
                "lon": longitude,
                "seen": max(0.0, age),
                "seen_pos": seen_pos,
                "flight": _field_value(flight, "callsign"),
                "flight_number": _field_value(flight, "flight_number"),
                "track": _field_value(flight, "track_deg"),
                "hex": flight.aircraft_icao24,
                "alt": _field_value(flight, "altitude_ft"),
                "altitude_ft": _field_value(flight, "altitude_ft"),
                "gspeed": _field_value(flight, "ground_speed_kt"),
                "speed_kt": _field_value(flight, "ground_speed_kt"),
                "vspeed": _field_value(flight, "vertical_speed_fpm"),
                "vertical_speed_fpm": _field_value(flight, "vertical_speed_fpm"),
                "squawk": _field_value(flight, "squawk"),
                "reg": _field_value(flight, "registration"),
                "registration": _field_value(flight, "registration"),
                "type": _field_value(flight, "aircraft_type"),
                "aircraft_type": _field_value(flight, "aircraft_type"),
                "from": _field_value(flight, "origin"),
                "origin": _field_value(flight, "origin"),
                "to": _field_value(flight, "destination"),
                "destination": _field_value(flight, "destination"),
                "on_ground": _field_value(flight, "on_ground"),
                "last_seen": last_seen.isoformat(),
            }
            required = {"fr24_id", "lat", "lon", "seen", "seen_pos"}
            record = {
                key: value for key, value in record.items()
                if key in required or value is not None
            }
            current.append((flight, record))
        return current

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            owner = self

            class Handler(BaseHTTPRequestHandler):
                server_version = "FR24CollectorAPI/1.0"

                def log_message(self, format_string: str, *args) -> None:
                    logger.info("API %s - %s", self.address_string(), format_string % args)

                def _send(self, status: int, payload: Any) -> None:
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
                    path = urlsplit(self.path).path.rstrip("/") or "/"
                    now = time.time()
                    try:
                        current = (
                            owner._current_flights(now)
                            if path in {"/health", "/aircraft"} or _V2_ROUTE.fullmatch(path)
                            else []
                        )
                        if path == "/":
                            self._send(200, {
                                "service": "FR24 Collector API",
                                "api_version": 1,
                                "endpoints": [
                                    "/health", "/aircraft",
                                    "/v2/lat/{latitude}/lon/{longitude}/dist/{distance_nm}",
                                    "/api/v1/status", "/api/v1/flights",
                                    "/api/v1/flights/{fr24_id}", "/api/v1/aircraft",
                                    "/api/v1/aircraft/{icao24}",
                                ],
                            })
                            return
                        if path == "/health":
                            self._send(200, {
                                "status": "ok",
                                "ok": True,
                                "service": "fr24-collector",
                                "api_version": 1,
                                "aircraft": len(current),
                                "collector_state": str(owner.state_provider()),
                                "now": int(now * 1000),
                            })
                            return
                        if path == "/aircraft":
                            items = [record for _, record in current]
                            self._send(200, {
                                "aircraft": items,
                                "count": len(items),
                                "timestamp": now,
                            })
                            return
                        match = _V2_ROUTE.fullmatch(path)
                        if match:
                            latitude, longitude, radius_nm = map(float, match.groups())
                            if (
                                not math.isfinite(latitude) or not math.isfinite(longitude)
                                or not math.isfinite(radius_nm)
                                or not -90 <= latitude <= 90
                                or not -180 <= longitude <= 180
                                or not 0 < radius_nm <= _API_MAX_RADIUS_NM
                            ):
                                self._send(400, {"msg": "Invalid latitude, longitude or distance (maximum 500 NM)"})
                                return
                            if owner.area_request_callback is not None:
                                owner.area_request_callback(latitude, longitude, radius_nm)
                            selected = []
                            for _, record in current:
                                distance = _distance_nm(
                                    latitude, longitude, record["lat"], record["lon"]
                                )
                                if distance <= radius_nm:
                                    selected.append((distance, record))
                            selected.sort(key=lambda item: item[0])
                            aircraft = [record for _, record in selected]
                            now_ms = int(now * 1000)
                            self._send(200, {
                                "ac": aircraft,
                                "msg": "No error",
                                "now": now_ms,
                                "total": len(aircraft),
                                "ctime": now_ms,
                                "ptime": 0,
                            })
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
