"""Safe local logging with bounded rotation and defensive secret redaction."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re


_SECRET_VALUE = re.compile(
    r"""(?ix)
    (["']?\b(?:cookie|set-cookie|authorization|proxy-authorization|x-api-key|
       api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|secret)\b["']?
       \s*[:=]\s*)
    (?:"[^"]*"|'[^']*'|Bearer\s+[^\s,;&]+|[^\s,;&]+)
    """
)
_QUERY_SECRET = re.compile(
    r"(?i)([?&](?:token|access_token|refresh_token|api_key|apikey|password|secret)=)[^&#\s]+"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")


def redact_sensitive_text(value: object) -> str:
    """Redact common credential/header/query patterns from arbitrary text."""
    text = str(value)
    text = _SECRET_VALUE.sub(r"\1[REDACTED]", text)
    text = _QUERY_SECRET.sub(r"\1[REDACTED]", text)
    return _BEARER.sub("Bearer [REDACTED]", text)


class RedactingFormatter(logging.Formatter):
    """Redact the fully rendered record, including exception tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_sensitive_text(super().format(record))


def configure_logging(
    log_directory: str | Path,
    *,
    level: int = logging.INFO,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
) -> logging.Logger:
    """Configure the application logger with UTF-8 rotating file output."""
    if max_bytes < 1 or backup_count < 0:
        raise ValueError("Invalid log rotation limits")
    directory = Path(log_directory)
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("fr24_collector")
    logger.setLevel(level)
    logger.propagate = False
    for handler in tuple(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    handler = RotatingFileHandler(
        directory / "fr24-collector.log",
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    handler.setFormatter(RedactingFormatter(
        "%(asctime)s %(levelname)s %(name)s %(threadName)s %(message)s"
    ))
    logger.addHandler(handler)
    return logger
