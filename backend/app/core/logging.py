"""Structured JSON logging with request correlation ID propagation."""

import logging
import sys
import uuid
from contextvars import ContextVar
from pythonjsonlogger import jsonlogger

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="system")


def get_correlation_id() -> str:
    """Return the active correlation ID for the current execution context."""
    return correlation_id_var.get()


def set_correlation_id(cid: str | None = None) -> str:
    """Set and return a correlation ID for the current execution context."""
    value = cid or str(uuid.uuid4())
    correlation_id_var.set(value)
    return value


class CorrelationFilter(logging.Filter):
    """Inject correlation_id into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id()
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for structured JSON output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    if root.handlers:
        root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    formatter = jsonlogger.JsonFormatter(
        "%(asctime)s %(levelname)s %(name)s %(correlation_id)s %(message)s"
    )
    handler.setFormatter(formatter)
    handler.addFilter(CorrelationFilter())
    root.addHandler(handler)
