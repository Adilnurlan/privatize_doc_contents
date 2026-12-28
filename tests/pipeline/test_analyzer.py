from collections.abc import Callable
from typing import ClassVar

import pytest
from presidio_analyzer import RecognizerResult

from engine.config import EngineSettings
from engine.core.detection.analyzer import AnalysisTooLong, Analyzer
from engine.core.detection.models import DetectionMethod, ReviewStatus
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document
from engine.models.registry import ModelNotInstalledError
from tests.conftest import FakeKazakhNer

pytestmark = pytest.mark.models

TEXT = """\
Договор № 15 от 01.02.2025

Исполнитель: Петров Сергей Николаевич, ИИН 900101300126, тел. +7 (701) 123-45-67,
e-mail s.petrov@mail.kz. Сергей Николаевич обязуется оказать услуги.

Келісімшартқа Нұрлан Әбдіқадыров қол қойды, ЖСН 850715400004.

The client contact is John Smith (john.smith@example.com), server 192.168.10.25.
Подписи: Иванов И.И., John Smith."""


def found(result: object) -> set[tuple[str, str]]:
    return {(e.entity_type, e.original_text) for e in result.entities}  # type: ignore[attr-defined]


def test_end_to_end_detection(analyzer: Analyzer) -> None:
    document = build_text_document(TEXT)
    result = analyzer.analyze(document)
    result.check_against(document)
    got = found(result)
    for expected in [
        ("KZ_IIN", "900101300126"),
        ("KZ_IIN", "850715400004"),
        ("PHONE_NUMBER", "+7 (701) 123-45-67"),
        ("EMAIL_ADDRESS", "s.petrov@mail.kz"),
        ("EMAIL_ADDRESS", "john.smith@example.com"),
        ("IP_ADDRESS", "192.168.10.25"),
        ("PERSON", "Нұрлан Әбдіқадыров"),
        ("PERSON", "Иванов И.И."),
        ("PERSON", "John Smith"),
    ]:
        assert expected in got, expected
    persons = {text for kind, text in got if kind == "PERSON"}
    assert any("Петров" in p for p in persons), persons
    # The e-mail local part must not also be reported as a name.
    assert ("PERSON", "john.smith") not in got
    assert all(e.status is ReviewStatus.PENDING for e in result.entities)


def test_languages_and_placeholders(analyzer: Analyzer) -> None:
    result = analyzer.analyze(build_text_document(TEXT))
    by_text = {e.original_text: e for e in result.entities}
    assert by_text["Нұрлан Әбдіқадыров"].language is Language.KK
    assert by_text["192.168.10.25"].language is Language.EN
    assert by_text["900101300126"].language is Language.RU
    smiths = [e for e in result.entities if e.original_text == "John Smith"]
    assert len(smiths) == 2
    assert len({e.suggested_replacement for e in smiths}) == 1
    assert smiths[0].suggested_replacement.startswith("[PERSON_")
    assert result.nlp_models["kk"] == "fake"
    assert result.nlp_models["ru"].startswith("ru_core_news_")


def test_repeated_name_is_propagated(analyzer: Analyzer) -> None:
    text = "Директор Айдар Сейтов подписал приказ.\n\nПриказ согласовал Айдар Сейтов лично."
    result = analyzer.analyze(build_text_document(text))
    aidars = [e for e in result.entities if e.original_text == "Айдар Сейтов"]
    assert len(aidars) == 2, [(e.original_text, e.detection_method) for e in result.entities]
    methods = {e.detection_method for e in aidars}
    assert methods <= {DetectionMethod.NER, DetectionMethod.PROPAGATED}


def test_entity_filter() -> None:
    analyzer = Analyzer(
        EngineSettings(entities=frozenset({"KZ_IIN"}), ner_languages=frozenset()),
        kazakh_ner_factory=None,
    )
    assert found(analyzer.analyze(build_text_document(TEXT))) == {
        ("KZ_IIN", "900101300126"),
        ("KZ_IIN", "850715400004"),
    }


def test_missing_kazakh_model_is_an_error_unless_degraded_allowed() -> None:
    def missing() -> None:
        raise ModelNotInstalledError("not installed")

    with pytest.raises(ModelNotInstalledError):
        Analyzer(EngineSettings(), kazakh_ner_factory=missing)  # type: ignore[arg-type]
    degraded = Analyzer(EngineSettings(allow_degraded=True), kazakh_ner_factory=missing)  # type: ignore[arg-type]
    result = degraded.analyze(build_text_document("Нұрлан Әбдіқадыров келді, ЖСН 850715400004."))
    assert [w.code for w in result.warnings] == ["kk_ner_unavailable", "ru_ner_fallback"]
    assert ("KZ_IIN", "850715400004") in found(result)
    # Russian falls back to spaCy.
    assert degraded.models["ru"].startswith("ru_core_news_md==")
    assert ("PERSON", "Анна Петрова") in found(
        degraded.analyze(build_text_document("Договор подписала Анна Петрова."))
    )


class _SharedFakeNer(FakeKazakhNer):
    """A fake XLM-R that, like the real one, serves Russian with the same model."""

    def for_language(self, language: str) -> FakeKazakhNer:
        other = _SharedFakeNer()
        other.supported_language = language
        other.NAMES = ("Ганнибал Тестовский",)
        return other

    def versions(self) -> dict[str, str]:
        return {self.supported_language: "fake"}


def test_russian_names_come_from_xlmr_when_it_serves_russian() -> None:
    analyzer = Analyzer(EngineSettings(), kazakh_ner_factory=_SharedFakeNer)
    assert analyzer.models["ru"] == "fake"
    assert analyzer.models["kk"] == "fake"
    result = analyzer.analyze(build_text_document("Договор подписал Ганнибал Тестовский."))
    assert ("PERSON", "Ганнибал Тестовский") in found(result)
    # spaCy's Russian pipeline is not loaded: only the blank tokenizer.
    assert ("PERSON", "Анна Петрова") not in found(
        analyzer.analyze(build_text_document("Договор подписала Анна Петрова."))
    )


class _AheadFakeNer(_SharedFakeNer):
    """One that can read ahead, and remembers what it was asked for."""

    ahead: ClassVar[list[str]] = []
    asked: ClassVar[list[str]] = []
    forgotten: ClassVar[list[bool]] = []

    def prepare(self, texts: list[str], stop: Callable[[], bool]) -> None:
        self.ahead.extend(texts)

    def forget(self) -> None:
        self.forgotten.append(True)

    def for_language(self, language: str) -> FakeKazakhNer:
        other = _AheadFakeNer()
        other.supported_language = language
        return other

    def analyze(self, text: str, *args: object, **kwargs: object) -> list[RecognizerResult]:
        self.asked.append(text)
        return super().analyze(text, *args, **kwargs)  # type: ignore[arg-type]


@pytest.fixture
def ahead() -> type[_AheadFakeNer]:
    for values in (_AheadFakeNer.ahead, _AheadFakeNer.asked, _AheadFakeNer.forgotten):
        values.clear()
    return _AheadFakeNer


def test_what_is_read_ahead_is_what_the_model_is_asked(ahead: type[_AheadFakeNer]) -> None:
    """A text read ahead for nothing is time lost; one left out is read alone, slowly."""
    text = (
        "Договор подписал Ганнибал Тестовский.\n\n"
        "Келісімге Нұрлан Әбдіқадыров қол қойды.\n\n"
        "Kelisimge Nurlan Ábdiqadyrov qol qoıdy, bul mańyzdy qujat.\n\n"
        "The agreement was signed by Анна Петрова yesterday in London.\n\n"
        "The agreement was signed by John Smith yesterday in London.\n\n"
        "12 500,00"
    )
    analyzer = Analyzer(EngineSettings(), kazakh_ner_factory=ahead)
    analyzer.analyze(build_text_document(text))
    with_letters = {t for t in ahead.asked if any(c.isalpha() for c in t)}
    assert len(with_letters) == 4
    assert {t for t in ahead.ahead if any(c.isalpha() for c in t)} == with_letters
    assert ahead.forgotten


def test_nothing_is_read_ahead_when_no_names_are_wanted(ahead: type[_AheadFakeNer]) -> None:
    settings = EngineSettings(entities=frozenset({"KZ_IIN", "PHONE_NUMBER"}))
    Analyzer(settings, kazakh_ner_factory=ahead).analyze(build_text_document(TEXT))
    assert ahead.ahead == []


def test_what_was_read_is_let_go_after_an_error(ahead: type[_AheadFakeNer]) -> None:
    analyzer = Analyzer(EngineSettings(max_seconds=1e-9), kazakh_ner_factory=ahead)
    with pytest.raises(AnalysisTooLong):
        analyzer.analyze(build_text_document(TEXT))
    assert ahead.forgotten


def test_russian_can_stay_with_spacy() -> None:
    settings = EngineSettings(xlmr_languages=frozenset({Language.KK}))
    analyzer = Analyzer(settings, kazakh_ner_factory=_SharedFakeNer)
    assert analyzer.models["ru"].startswith("ru_core_news_md==")
    assert ("PERSON", "Анна Петрова") in found(
        analyzer.analyze(build_text_document("Договор подписала Анна Петрова."))
    )


def test_xlmr_is_not_used_for_languages_it_was_not_measured_on() -> None:
    with pytest.raises(ValueError, match="Kazakh and Russian only"):
        EngineSettings(xlmr_languages=frozenset({Language.EN}))


def test_missing_spacy_model_is_an_error() -> None:
    settings = EngineSettings(spacy_models={Language.EN: "en_core_web_does_not_exist"})
    with pytest.raises(ModelNotInstalledError):
        Analyzer(settings, kazakh_ner_factory=None)


def test_another_pipeline_of_a_language_keeps_its_labels() -> None:
    # A pipeline missing from the registry ("ru_core_news_lg" for the listed md) shares
    # the language's label scheme; before, all its labels were ignored and it found nothing.
    from engine.core.detection.nlp_engine import LocalSpacyNlpEngine

    engine = LocalSpacyNlpEngine({Language.RU: "ru_core_news_lg", Language.KK: None})
    mapping = engine.ner_model_configuration.model_to_presidio_entity_mapping
    assert mapping is not None
    assert mapping["PER"] == "PERSON"
