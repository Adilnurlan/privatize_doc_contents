import io
import logging

import pytest

from engine.safe_logging import REDACTED, ScrubbingFormatter, scrub, sensitive_values

SECRET_NAME = "Асель Нурланова"
SECRET_IIN = "900101300123"


@pytest.fixture
def capture() -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(ScrubbingFormatter("%(message)s"))
    logger = logging.getLogger("tests.safe_logging")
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
