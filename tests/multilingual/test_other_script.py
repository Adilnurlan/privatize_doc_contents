"""Words of the other script inside a language run (Phase 4, step 8). Invented names."""

from __future__ import annotations

import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer, other_script
from engine.core.detection.language import ScriptLanguageDetector
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document
from tests.conftest import FakeKazakhNer

detector = ScriptLanguageDetector()


def _stretches(text: str, language: Language) -> tuple[Language, list[str]] | None:
    other = other_script(text, language, detector)
    if other is None:
        return None
    return other.language, [text[s:e] for s, e in other.stretches]


def test_cyrillic_words_in_an_english_run_are_read_as_russian_or_kazakh() -> None:
    assert _stretches("Please send the NDA to Сергей Петров by Friday.", Language.EN) == (
        Language.RU,
        ["Сергей Петров"],
    )
    assert _stretches("Signed by Нұрлан Әбдіқадыров today.", Language.EN) == (
        Language.KK,
        ["Нұрлан Әбдіқадыров"],
    )


def test_latin_words_in_a_russian_or_kazakh_run_are_read_as_english() -> None:
    assert _stretches("Ответственный: M. Clark, отдел продаж.", Language.RU) == (
        Language.EN,
        ["M. Clark"],
    )
    assert _stretches("Жоба жетекшісі Michael Clark болды.", Language.KK) == (
        Language.EN,
        ["Michael Clark"],
    )


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("The contract was signed in London.", Language.EN),
        ("Договор подписан в Москве.", Language.RU),
        # Words of the other script that cannot begin a name.
        ("The term «договор» means a contract.", Language.EN),
        ("Сервер работает на linux и nginx.", Language.RU),
        # Kazakh in Latin letters is read through Cyrillic already.
        ("Kelisimshartqa Nurlan qol qoidy.", Language.KK),
    ],
)
def test_no_other_script(text: str, language: Language) -> None:
    assert other_script(text, language, detector) is None


def _found(analyzer: Analyzer, text: str) -> set[tuple[str, str, Language]]:
    result = analyzer.analyze(build_text_document(text))
    return {(e.entity_type, e.original_text, e.language) for e in result.entities}


@pytest.mark.models
def test_a_russian_name_in_an_english_sentence_is_a_name(analyzer: Analyzer) -> None:
    found = _found(analyzer, "Please send the NDA to Сергей Петров by Friday.")
    assert ("PERSON", "Сергей Петров", Language.RU) in found
    # The English model's reading of it (an organization) is dropped.
    assert not any(t == "Сергей Петров" for k, t, _ in found if k != "PERSON")


@pytest.mark.models
def test_a_kazakh_name_in_an_english_sentence_is_read_by_the_kazakh_model(
    analyzer: Analyzer,
) -> None:
    found = _found(analyzer, "Please send the NDA to Нұрлан Әбдіқадыров today.")
    assert ("PERSON", "Нұрлан Әбдіқадыров", Language.KK) in found


class _SurnameOnlyNer(FakeKazakhNer):
    """A Russian model that, like XLM-R on some lines, finds a Latin surname without its
    initial."""

    def for_language(self, language: str) -> FakeKazakhNer:
        other = _SurnameOnlyNer()
        other.supported_language = language
        other.NAMES = ("Clark",)
        return other

    def versions(self) -> dict[str, str]:
        return {self.supported_language: "fake"}


@pytest.fixture(scope="module")
def surname_only() -> Analyzer:
    return Analyzer(EngineSettings(), kazakh_ner_factory=_SurnameOnlyNer)


@pytest.mark.models
def test_the_english_reading_widens_a_name_in_a_russian_sentence(surname_only: Analyzer) -> None:
    found = _found(surname_only, "Ответственный по проекту: M. Clark, отдел продаж.")
    assert {t for k, t, _ in found if k == "PERSON"} == {"M. Clark"}


@pytest.mark.models
def test_the_english_reading_adds_no_names_of_its_own(surname_only: Analyzer) -> None:
    # The Russian model found nothing here; what the English one reads in the Latin words
    # is not taken.
    for text in (
        "По данным портала Insidefacebook, выручка выросла.",
        "Компания Harles und Jentzsch выпускает корма.",
    ):
        assert not any(k == "PERSON" for k, _, _ in _found(surname_only, text)), text


@pytest.mark.models
def test_latin_words_in_a_russian_sentence_are_not_names_by_themselves(
    analyzer: Analyzer,
) -> None:
    # Out of context the English model calls brands and titles names.
    for text in (
        "Вечером в клубе играли песни Depeche Mode и других групп.",
        "Завод начал собирать автомобили Skoda Octavia в прошлом году.",
    ):
        assert not any(k == "PERSON" for k, _, _ in _found(analyzer, text)), text


@pytest.mark.models
def test_only_the_asked_types_are_looked_for_in_the_other_script() -> None:
    analyzer = Analyzer(
        EngineSettings(entities=frozenset({"EMAIL_ADDRESS"})),
        kazakh_ner_factory=FakeKazakhNer,
    )
    assert _found(analyzer, "Please send the NDA to Нұрлан Әбдіқадыров today.") == set()
