"""Structured logging.

Emits either human-readable or JSON lines. A `request_id` context var is bound
per request by middleware so every log line during a request is correlated.

SECURITY: never log API keys, passwords, tokens, or full auth headers. The
formatters here only emit fields that are explicitly provided.
"""
from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar

from app.core.config import settings

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Fields we consider "extra" and worth surfacing in structured logs.
_RESERVED = {
    "endpoint",
    "method",
    "status_code",
    "latency_ms",
    "error_type",
}


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        rid = request_id_var.get()
        if rid:
            payload["request_id"] = rid
        for key in _RESERVED:
            if key in record.__dict__:
                payload[key] = record.__dict__[key]
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class _TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        rid = request_id_var.get()
        prefix = f"[{rid}] " if rid else ""
        base = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {prefix}{record.name}: {record.getMessage()}"
        extras = " ".join(
            f"{k}={record.__dict__[k]}" for k in _RESERVED if k in record.__dict__
        )
        if extras:
            base = f"{base} | {extras}"
        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"
        return base


def configure_logging() -> None:
    root = logging.getLogger()
    root.setLevel(settings.log_level.upper())
    # Reset handlers so re-imports (e.g. under reload) don't duplicate output.
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter() if settings.log_json else _TextFormatter())
    root.addHandler(handler)

    # Uvicorn access logs are noisy and duplicate our request middleware log.
    logging.getLogger("uvicorn.access").disabled = True
    # SECURITY: httpx logs full request URLs at INFO. The Telegram Bot API puts the
    # bot token in the URL, so these logs must never be emitted.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
