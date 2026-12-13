"""One-shot LiveFeed request orchestration with bounded retry and decode checks.

HAR loading and protobuf area-body construction are handled by the request
builder; this executor owns transport, rate limiting, retries and decoding.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import time
from typing import Callable, Mapping

from ..decoder.livefeed import DecodedLiveFeed, GrpcRpcError, decode_livefeed_body
from .rate_limiter import RateLimiter
from .retry import RetryManager
from .transport import Http2Transport, TransportResponse


class LiveFeedRequestError(RuntimeError):
    pass


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        try:
            target = parsedate_to_datetime(value)
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            moment = now or datetime.now(timezone.utc)
            return max(0.0, (target - moment).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


class LiveFeedExecutor:
    def __init__(
        self,
        transport: Http2Transport,
        *,
        rate_limiter: RateLimiter,
        retry_manager: RetryManager,
        sleeper: Callable[[float], None] = time.sleep,
        capture_store=None,
        decoder_version: str = "fr24-protobuf-bridge/0.1",
    ) -> None:
        self.transport = transport
        self.rate_limiter = rate_limiter
        self.retry_manager = retry_manager
        self.sleeper = sleeper
        self.capture_store = capture_store
        self.decoder_version = decoder_version

    def fetch(
        self,
        *,
        url: str,
        body: bytes,
        headers: Mapping[str, str],
        request_index: int,
    ) -> DecodedLiveFeed:
        attempt = 0
        while True:
            self.rate_limiter.acquire()
            try:
                response: TransportResponse = self.transport.post(url, body, headers)
            except Exception as exc:
                name = type(exc).__name__.lower()
                if "timeout" in name:
                    category = "timeout"
                elif "dns" in name:
                    category = "dns"
                elif "connect" in name or "network" in name or "readerror" in name or "writeerror" in name or "protocolerror" in name:
                    category = "connection"
                else:
                    raise LiveFeedRequestError(f"Unexpected transport exception: {type(exc).__name__}") from exc
                decision = self.retry_manager.decide(
                    attempt=attempt, error_category=category,
                )
                if not decision.retry:
                    raise LiveFeedRequestError(f"LiveFeed transport failed: {type(exc).__name__}") from exc
                self.sleeper(decision.delay_seconds)
                attempt += 1
                continue

            if response.status_code == 429:
                retry_after = parse_retry_after(response.headers.get("retry-after"))
                decision = self.retry_manager.decide(
                    attempt=attempt,
                    http_status=429,
                    retry_after_seconds=retry_after,
                )
            elif response.status_code in (401, 403):
                decision = self.retry_manager.decide(attempt=attempt, http_status=response.status_code)
            elif response.status_code >= 500:
                decision = self.retry_manager.decide(attempt=attempt, http_status=response.status_code)
            elif not (200 <= response.status_code < 300):
                decision = self.retry_manager.decide(attempt=attempt, http_status=response.status_code)
            elif not response.content:
                raise LiveFeedRequestError("LiveFeed returned an empty HTTP response")
            else:
                capture_record = None
                capture_error = None
                if self.capture_store is not None:
                    try:
                        capture_record = self.capture_store.save(
                            response.content,
                            request_index=request_index,
                        )
                    except Exception as exc:
                        capture_error = f"{type(exc).__name__}: {exc}"
                try:
                    decoded = decode_livefeed_body(response.content, request_index)
                except GrpcRpcError as exc:
                    if capture_record is not None:
                        try:
                            self.capture_store.mark_failed(capture_record, str(exc))
                        except Exception as capture_exc:
                            capture_error = f"Capture status update failed: {capture_exc}"
                    decision = self.retry_manager.decide(
                        attempt=attempt, grpc_status=exc.status,
                    )
                    if decision.retry:
                        self.sleeper(decision.delay_seconds)
                        attempt += 1
                        continue
                    raise LiveFeedRequestError(f"LiveFeed RPC failed: {exc}") from exc
                except Exception as exc:
                    if capture_record is not None:
                        try:
                            self.capture_store.mark_failed(capture_record, str(exc))
                        except Exception as capture_exc:
                            capture_error = f"Capture status update failed: {capture_exc}"
                    raise LiveFeedRequestError(f"LiveFeed response decode failed: {exc}") from exc
                if capture_record is not None:
                    try:
                        self.capture_store.mark_processed(
                            capture_record,
                            decoder_version=self.decoder_version,
                        )
                    except Exception as exc:
                        capture_error = f"Capture status update failed: {type(exc).__name__}: {exc}"
                return replace(
                    decoded,
                    capture_path=(capture_record.relative_path if capture_record is not None else None),
                    capture_error=capture_error,
                )

            if not decision.retry:
                raise LiveFeedRequestError(
                    f"LiveFeed request stopped: {decision.action} ({decision.reason})"
                )
            self.sleeper(decision.delay_seconds)
            attempt += 1
