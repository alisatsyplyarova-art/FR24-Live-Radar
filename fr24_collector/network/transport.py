"""HTTP/2 transport with strict request-header allowlist."""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Mapping


_ALLOWED_HEADERS = {
    "content-type", "x-grpc-web", "x-user-agent", "fr24-device-id",
    "fr24-platform", "origin", "referer", "user-agent", "accept",
}


def sanitize_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return only protocol headers; Cookie and Authorization are always dropped."""
    return {
        str(key): str(value)
        for key, value in headers.items()
        if str(key).lower() in _ALLOWED_HEADERS
    }


@dataclass(frozen=True)
class TransportResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes
    duration_ms: float
    http_version: str


class Http2Transport:
    def __init__(self, timeout_seconds: float = 20.0) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        try:
            import httpx
        except ImportError as exc:
            raise RuntimeError("Install requirements-collector.txt to enable HTTP/2 transport") from exc
        self._client = httpx.Client(http2=True, timeout=timeout_seconds)

    def post(self, url: str, body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        safe_headers = sanitize_request_headers(headers)
        started = time.monotonic()
        response = self._client.post(url, content=body, headers=safe_headers)
        duration_ms = (time.monotonic() - started) * 1000.0
        return TransportResponse(
            status_code=response.status_code,
            headers={key.lower(): value for key, value in response.headers.items()},
            content=response.content,
            duration_ms=duration_ms,
            http_version=response.http_version,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "Http2Transport":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
