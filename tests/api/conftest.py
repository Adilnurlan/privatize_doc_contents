from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.api.helpers import Api, make_api


@pytest.fixture
def api(tmp_path: Path) -> Iterator[Api]:
    made = make_api(tmp_path / "docs")
    yield made
    made.engine.shutdown()
