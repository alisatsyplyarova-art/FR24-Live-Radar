"""Bounded retry classification for HTTP and gRPC responses."""
from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Callable


@dataclass(frozen=True)
class RetryDecision:
    retry: bool
    delay_seconds: float
    action: str
    reason: str


class RetryManager:
    def __init__(
        self,
        *,
        base_delay_seconds: float = 2.0,
        max_delay_seconds: float = 300.0,
        max_attempts: int = 5,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        if base_delay_seconds <= 0 or max_delay_seconds < base_delay_seconds:
            raise ValueError("Invalid retry delay bounds")
        if max_attempts < 0:
            raise ValueError("max_attempts must be non-negative")
        self.base = float(base_delay_seconds)
        self.cap = float(max_delay_seconds)
        self.max_attempts = int(max_attempts)
        self._jitter = jitter

    def decide(
        self,
        *,
        attempt: int,
        http_status: int | None = None,
        grpc_status: int | None = None,
        error_category: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> RetryDecision:
        if attempt < 0:
            raise ValueError("attempt must be non-negative")
        if http_status in (401, 403):
            return RetryDecision(False, 0.0, "pause_and_notify", f"HTTP {http_status}")
        if http_status == 429:
            if attempt >= self.max_attempts:
                return RetryDecision(False, 0.0, "stop_retries", "Retry limit reached: HTTP 429")
            delay = retry_after_seconds if retry_after_seconds is not None else self._backoff(attempt)
            return RetryDecision(True, min(self.cap, max(0.0, float(delay))), "rate_limited", "HTTP 429")
        if grpc_status not in (None, 0):
            retryable = grpc_status in (4, 8, 13, 14)
            if not retryable:
                return RetryDecision(False, 0.0, "report_rpc_error", f"gRPC status {grpc_status}")
            return self._bounded(attempt, "retry_rpc", f"gRPC status {grpc_status}")
        if http_status is not None and 500 <= http_status <= 599:
            return self._bounded(attempt, "retry_server_error", f"HTTP {http_status}")
        if error_category in {"timeout", "dns", "connection", "network"}:
            return self._bounded(attempt, "retry_network_error", error_category)
        if http_status is not None and 200 <= http_status < 300:
            return RetryDecision(False, 0.0, "success", "HTTP response accepted")
        return RetryDecision(False, 0.0, "report_error", "Non-retryable response")

    def _backoff(self, attempt: int) -> float:
        raw = min(self.cap, self.base * (2 ** min(attempt, 30)))
        jitter_value = min(1.0, max(0.0, float(self._jitter())))
        return min(self.cap, raw + raw * 0.25 * jitter_value)

    def _bounded(self, attempt: int, action: str, reason: str) -> RetryDecision:
        if attempt >= self.max_attempts:
            return RetryDecision(False, 0.0, "stop_retries", f"Retry limit reached: {reason}")
        return RetryDecision(True, self._backoff(attempt), action, reason)
