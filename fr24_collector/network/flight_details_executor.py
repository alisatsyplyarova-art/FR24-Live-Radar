"""FlightDetails request executor sharing LiveFeed rate-limit and retry policy."""
from __future__ import annotations

import time
from typing import Callable, Mapping

from ..decoder.flight_details import (
    FlightDetailsError, FlightDetailsGrpcError, FlightNotFoundError,
    build_flight_details_request, decode_flight_details_response,
)
from .livefeed_executor import parse_retry_after
from .rate_limiter import RateLimiter
from .retry import RetryManager
from .transport import Http2Transport, TransportResponse
from ..decoder.flight_details import FLIGHT_DETAILS_URL


class FlightDetailsRequestError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False):
        self.retryable = retryable
        super().__init__(message)


class FlightDetailsExecutor:
    def __init__(
        self,
        transport: Http2Transport,
        *,
        headers: Mapping[str, str],
        rate_limiter: RateLimiter,
        retry_manager: RetryManager,
        sleeper: Callable[[float], None] = time.sleep,
        url: str = FLIGHT_DETAILS_URL,
    ) -> None:
        self.transport = transport
        self.headers = dict(headers)
        self.rate_limiter = rate_limiter
        self.retry_manager = retry_manager
        self.sleeper = sleeper
        self.url = url

    def fetch(
        self,
        flight_id: int,
        *,
        verbose: bool = True,
        restriction_mode: int = 0,
    ):
        body = build_flight_details_request(
            flight_id,
            verbose=verbose,
            restriction_mode=restriction_mode,
        )
        attempt = 0
        while True:
            self.rate_limiter.acquire()
            try:
                response: TransportResponse = self.transport.post(
                    self.url, body, self.headers,
                )
            except Exception as exc:
                name = type(exc).__name__.lower()
                if "timeout" in name:
                    category = "timeout"
                elif "dns" in name:
                    category = "dns"
                elif any(token in name for token in (
                    "connect", "network", "readerror", "writeerror", "protocolerror",
                )):
                    category = "connection"
                else:
                    raise FlightDetailsRequestError(
                        f"Unexpected transport exception: {type(exc).__name__}"
                    ) from exc
                decision = self.retry_manager.decide(
                    attempt=attempt, error_category=category,
                )
                if not decision.retry:
                    raise FlightDetailsRequestError(
                        f"FlightDetails transport stopped: {decision.reason}",
                        retryable=decision.action == "stop_retries",
                    ) from exc
                self.sleeper(decision.delay_seconds)
                attempt += 1
                continue

            if response.status_code == 429:
                decision = self.retry_manager.decide(
                    attempt=attempt,
                    http_status=429,
                    retry_after_seconds=parse_retry_after(
                        response.headers.get("retry-after")
                    ),
                )
            elif response.status_code in (401, 403):
                decision = self.retry_manager.decide(
                    attempt=attempt, http_status=response.status_code,
                )
            elif response.status_code >= 500:
                decision = self.retry_manager.decide(
                    attempt=attempt, http_status=response.status_code,
                )
            elif not (200 <= response.status_code < 300):
                decision = self.retry_manager.decide(
                    attempt=attempt, http_status=response.status_code,
                )
            elif not response.content:
                raise FlightDetailsRequestError("FlightDetails returned an empty HTTP response")
            else:
                try:
                    return decode_flight_details_response(response.content, flight_id)
                except FlightNotFoundError:
                    raise
                except FlightDetailsGrpcError as exc:
                    decision = self.retry_manager.decide(
                        attempt=attempt, grpc_status=exc.status,
                    )
                    if not decision.retry:
                        raise
                    self.sleeper(decision.delay_seconds)
                    attempt += 1
                    continue
                except FlightDetailsError as exc:
                    raise FlightDetailsRequestError(
                        f"FlightDetails response decode failed: {exc}"
                    ) from exc

            if not decision.retry:
                raise FlightDetailsRequestError(
                    f"FlightDetails request stopped: {decision.action} ({decision.reason})",
                    retryable=decision.action == "stop_retries" and response.status_code >= 429,
                )
            self.sleeper(decision.delay_seconds)
            attempt += 1
