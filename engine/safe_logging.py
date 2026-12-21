"""Logging that cannot leak document content.

Policy: engine code logs entity types, counts and ids only, never text. As defence in
depth, the handler installed by :func:`configure_logging` formats records with
:class:`ScrubbingFormatter`, which removes every value registered through
:func:`sensitive_values` from the final output, including tracebacks and messages produced
by third-party libraries such as Presidio.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

__all__ = [
    "REDACTED",
    "ScrubbingFormatter",
    "configure_logging",
    "scrub",
    "sensitive_values",
]

REDACTED = "[REDACTED]"

# Values currently being processed. Scoped per context so concurrent jobs do not mix.
_active_values: ContextVar[frozenset[str]] = ContextVar("_active_values", default=frozenset())

# Third-party loggers that may echo input text at verbose levels.
_NOISY_LOGGERS = ("presidio-analyzer", "presidio_analyzer", "spacy", "transformers")
_HANDLER_MARK = "_privacy_engine_handler"


@contextmanager
def sensitive_values(values: Iterable[str]) -> Iterator[None]:
    """Register values that must never appear in log output while the block runs."""
    extra = frozenset(v for v in values if v)
    token = _active_values.set(_active_values.get() | extra)
    try:
        yield
    finally:
        _active_values.reset(token)


def scrub(message: str, values: Iterable[str] | None = None) -> str:
    """Replace every registered (or given) value in ``message`` with ``[REDACTED]``."""
    pool = _active_values.get() if values is None else values
    # Longest first, so a value that contains another value is removed whole.
    for value in sorted(pool, key=len, reverse=True):
        if value and value in message:
            message = message.replace(value, REDACTED)
    return message


class ScrubbingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return scrub(super().format(record))


def configure_logging(level: int = logging.WARNING) -> None:
    """Install one stderr handler with the scrubbing formatter. Idempotent."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            root.removeHandler(handler)
    handler = logging.StreamHandler()
    setattr(handler, _HANDLER_MARK, True)
    handler.setFormatter(ScrubbingFormatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(level)
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))
