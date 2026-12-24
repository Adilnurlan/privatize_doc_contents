"""Logging that cannot leak document content.

Policy: engine code logs entity types, counts and ids only, never text. The handler
installed by :func:`configure_logging` formats records with :class:`ScrubbingFormatter`:

* a library's message is withheld; its logger, level and exception type are kept. A
  library cannot know what is a value: uvicorn logs an exception's message with its
  traceback, and an exception's message may quote the document;
* a traceback keeps its frames (file, line, function) and the exception types, never
  the exceptions' messages;
* every value registered through :func:`sensitive_values` is removed from what is left;
* Python warnings are logged by category and place, without their message, and MuPDF's
  own messages to stderr are off.
"""

from __future__ import annotations

import logging
import traceback
import warnings
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from types import TracebackType

__all__ = [
    "REDACTED",
    "WITHHELD",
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


_ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]

# Loggers whose messages follow the policy above: the engine's own.
_OWN_LOGGERS = ("engine", "__main__")
WITHHELD = "message withheld: a library's message may quote the document"


def _own(name: str) -> bool:
    return any(name == own or name.startswith(own + ".") for own in _OWN_LOGGERS)


class ScrubbingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # A copy: another handler may have cached the full traceback text in exc_text.
        record = logging.makeLogRecord(record.__dict__)
        record.exc_text = None
        if not _own(record.name):
            record.msg, record.args = WITHHELD, None
        return scrub(super().format(record))

    def formatException(self, ei: _ExcInfo) -> str:
        """Frames and exception types; no exception's message."""
        _, exc_value, exc_tb = ei
        lines: list[str] = []
        seen: set[int] = set()
        error: BaseException | None = exc_value
        chain: list[BaseException] = []
        while error is not None and id(error) not in seen:
            seen.add(id(error))
            chain.append(error)
            error = error.__cause__ or error.__context__
        for index, error in enumerate(reversed(chain)):
            if index:
                lines.append("During handling of it, another exception occurred:")
            lines.append("Traceback (most recent call last):")
            tb = exc_tb if error is exc_value else error.__traceback__
            for frame in traceback.extract_tb(tb):
                lines.append(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}')
            lines.append(f"{type(error).__module__}.{type(error).__qualname__} (message withheld)")
        return "\n".join(lines)


def _show_warning(
    message: Warning | str,
    category: type[Warning],
    filename: str,
    lineno: int,
    file: object = None,
    line: str | None = None,
) -> None:
    """A warning by its category and place; its text may quote the document."""
    logging.getLogger("engine.warnings").warning("%s at %s:%d", category.__name__, filename, lineno)


def configure_logging(level: int = logging.WARNING) -> None:
    """Install one stderr handler with the scrubbing formatter, and log Python warnings
    without their text. Idempotent."""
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
    warnings.showwarning = _show_warning
    _quiet_mupdf()


def _quiet_mupdf() -> None:
    """MuPDF prints its errors to stderr itself, past logging; they can quote a token of
    a damaged PDF. The engine reports damaged files through its own errors."""
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - a dependency of the engine
        return
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
