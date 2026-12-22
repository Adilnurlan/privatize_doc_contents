import pytest

from engine.config import EngineSettings
from engine.core.detection.entity_types import BIC, BUILTIN_ENTITY_TYPES, DEFAULT_ENTITY_TYPES
from engine.recognizers.common.bic import BicRecognizer, normalize_bic
from tests.detection.helpers import found, results


@pytest.fixture
def recognizer() -> BicRecognizer:
    return BicRecognizer("ru")


def test_off_by_default() -> None:
    assert BIC in BUILTIN_ENTITY_TYPES
    assert BIC not in DEFAULT_ENTITY_TYPES
    assert BIC not in EngineSettings().entities


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("БИК PRMRKZKA", "PRMRKZKA"),
        ("SWIFT: PRMRKZKAXXX.", "PRMRKZKAXXX"),
        ("(PRMRKZ2A)", "PRMRKZ2A"),
    ],
)
def test_finds_kazakh_bics(recognizer: BicRecognizer, text: str, expected: str) -> None:
    assert found(recognizer, text) == [expected]


@pytest.mark.parametrize(
    "text",
    ["DEUTDEFF", "BUSINESS", "prmrkzka", "PRMRKZKA-2", "XPRMRKZKA", "PRMRKZKAXX"],
)
def test_rejects_other_codes(recognizer: BicRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


def test_label_raises_the_score(recognizer: BicRecognizer) -> None:
    bare, labelled = results(recognizer, "PRMRKZKA\nБИК PRMRKZKA")
    assert bare.score == pytest.approx(BicRecognizer.SCORE)
    assert labelled.score > bare.score


def test_head_office_branch_is_the_same_bank() -> None:
    assert normalize_bic("PRMRKZKAXXX") == normalize_bic("prmrkzka") == "PRMRKZKA"
    assert normalize_bic("PRMRKZKA001") == "PRMRKZKA001"
