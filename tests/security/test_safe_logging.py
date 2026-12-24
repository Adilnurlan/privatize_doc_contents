import io
import logging
import warnings

import pytest

from engine.safe_logging import (
    REDACTED,
    WITHHELD,
    ScrubbingFormatter,
    configure_logging,
    scrub,
    sensitive_values,
)

SECRET_NAME = "Асель Нурланова"
SECRET_IIN = "900101300123"


@pytest.fixture
def capture() -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(ScrubbingFormatter("%(message)s"))
    logger = logging.getLogger("engine.tests.safe_logging")  # an engine logger
    logger.handlers = [handler]
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return logger, stream


def test_registered_values_are_scrubbed_from_messages_and_args(
    capture: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, stream = capture
    with sensitive_values([SECRET_NAME, SECRET_IIN]):
        logger.debug("found %s with id %s", SECRET_NAME, SECRET_IIN)
        logger.warning(f"inline {SECRET_NAME}")
    out = stream.getvalue()
    assert SECRET_NAME not in out
    assert SECRET_IIN not in out
    assert out.count(REDACTED) == 3


def test_tracebacks_are_scrubbed(capture: tuple[logging.Logger, io.StringIO]) -> None:
    logger, stream = capture
    with sensitive_values([SECRET_IIN]):
        try:
            raise ValueError(f"bad value {SECRET_IIN}")
        except ValueError:
            logger.exception("failure")
    assert SECRET_IIN not in stream.getvalue()


def test_values_are_scoped_to_the_block(capture: tuple[logging.Logger, io.StringIO]) -> None:
    logger, stream = capture
    with sensitive_values([SECRET_IIN]):
        pass
    logger.info("public %s", "data")
    assert "public data" in stream.getvalue()


def test_longest_value_is_removed_whole() -> None:
    assert scrub("Нурланова Асель", ["Асель", "Нурланова Асель"]) == REDACTED


def _formatted(name: str, build: object = None) -> str:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(ScrubbingFormatter("%(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger(name)
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    try:
        raise KeyError(f"ячейка {SECRET_NAME}") from ValueError(f"код {SECRET_IIN}")
    except KeyError:
        logger.exception("Exception in ASGI application: %s", SECRET_NAME)
    return stream.getvalue()


def test_a_librarys_message_is_withheld() -> None:
    # Nothing registered the values: a library logs them with its own message (uvicorn
    # logs every exception of a request with its traceback).
    out = _formatted("uvicorn.error")
    assert SECRET_NAME not in out
    assert SECRET_IIN not in out
    assert WITHHELD in out
    assert "ERROR uvicorn.error" in out


def test_a_traceback_keeps_frames_and_types_without_messages() -> None:
    out = _formatted("engine.tests.traceback")
    assert SECRET_NAME not in out.split("\n", 1)[1]  # the engine's own message is kept
    assert SECRET_IIN not in out
    assert "builtins.KeyError (message withheld)" in out
    assert "builtins.ValueError (message withheld)" in out
    assert out.index("ValueError") < out.index("KeyError")  # the cause first, as Python
    assert "test_safe_logging.py" in out
    assert "in _formatted" in out


def test_a_traceback_cached_by_another_handler_is_not_reused() -> None:
    record = logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1, "x", None, None)
    try:
        raise ValueError(SECRET_IIN)
    except ValueError:
        import sys

        record.exc_info = sys.exc_info()
    logging.Formatter().format(record)  # caches the full traceback in record.exc_text
    assert SECRET_IIN in (record.exc_text or "")
    assert SECRET_IIN not in ScrubbingFormatter().format(record)


@pytest.fixture
def configured() -> object:
    """configure_logging, with the root logger and warnings put back afterwards."""
    saved = warnings.showwarning
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    configure_logging()
    yield
    warnings.showwarning = saved
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
    root.setLevel(level)


@pytest.mark.usefixtures("configured")
def test_warnings_are_logged_without_their_text(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING), warnings.catch_warnings():
        warnings.simplefilter("always", UserWarning)
        warnings.warn(f"cell value {SECRET_NAME}", UserWarning, stacklevel=1)
    assert SECRET_NAME not in caplog.text
    assert "UserWarning at" in caplog.text


@pytest.mark.usefixtures("configured")
def test_mupdf_prints_nothing_itself() -> None:
    import pymupdf

    assert pymupdf.TOOLS.mupdf_display_errors() is False
    assert pymupdf.TOOLS.mupdf_display_warnings() is False
