"""Kazakh in the Latin alphabet: detection, transliteration, analysis. Invented values."""

from __future__ import annotations

import pytest

from engine.core.detection.analyzer import Analyzer
from engine.core.detection.language import ScriptLanguageDetector
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document
from engine.core.kazakh_latin import (
    is_kazakh_latin,
    is_latin_script,
    kazakh_latin_version,
    to_cyrillic,
    to_latin,
)

CYRILLIC = (
    "Сәрсенбаев Асқар Қайратұлы, Алматы қаласы, Абай даңғылы, 10 үй. Данияр Ысқақов "
    "және Айгерім Нұрланова бойынша шешім қабылдады. Ұлжан Үсенова, Шымкент, ауыл, "
    "Сейітқали, Сүлейменов, Нұрсұлтан Әлиевтің үйі, ӨТІНІШ, Щукин."
)


@pytest.mark.parametrize("version", ["2021", "2018"])
def test_round_trip(version: str) -> None:
    latin = to_latin(CYRILLIC, version)  # type: ignore[arg-type]
    assert to_cyrillic(latin.text).text == CYRILLIC


def test_the_two_versions() -> None:
    assert to_latin("Шымкент, Ұлжан, үй, Айгерім", "2021").text == "Şymkent, Ūljan, üi, Aigerım"
    assert to_latin("Шымкент, Ұлжан, үй, Айгерім", "2018").text == "Shymkent, Uljan, úı, Aıgerim"
    assert to_latin("ӨТІНІШ", "2021").text == "ÖTINIŞ"
    assert kazakh_latin_version("Şymkent, Ūljan") == "2021"
    assert kazakh_latin_version("Shymkent, Uljan, úı") == "2018"
    # No letter of either: the latest.
    assert kazakh_latin_version("Almaty") == "2021"


def test_typed_without_special_letters_and_passport_spellings() -> None:
    assert to_cyrillic("Qairat Suleimenov jäne Aigerim boiynşa").text == (
        "Қайрат Сулейменов және Айгерим бойынша"
    )
    assert to_cyrillic("Daniyar, Kayrat, Zhanna, Baurzhan").text == (
        "Данияр, Кайрат, Жанна, Бауржан"
    )


def test_offsets_map_back() -> None:
    text = "Şartqa Särsenbaev Asqar qol qoidy."
    cyrillic = to_cyrillic(text)
    start = cyrillic.text.index("Сәрсенбаев Асқар")
    begin, end = cyrillic.source_span(start, start + len("Сәрсенбаев Асқар"))
    assert text[begin:end] == "Särsenbaev Asqar"
    # After "ia" became "я", the offsets still match the characters.
    text = "Omarov Daniiar Qanatūly, mekenjaiy"
    cyrillic = to_cyrillic(text)
    assert len(cyrillic.offsets) == len(cyrillic.text) + 1
    start = cyrillic.text.index("Омаров")
    end = cyrillic.text.index(",")
    assert cyrillic.source_span(start, end) == (0, text.index(","))
    # A digraph is two Latin letters for one Cyrillic.
    shymkent = to_cyrillic("Shymkent qalasy")
    assert shymkent.source_span(0, 7) == (0, 8)


@pytest.mark.parametrize(
    "text",
    [
        "Tapsyrys berușı jäne oryndauşy osy şartty jasasty.",
        "Tapsyrys berýshi jáne oryndaýshy osy shartty jasasty.",
        "Särsenbaev Asqar Qairatūly",
        "Almaty q., Abai dañğyly, 10 üi",
    ],
)
def test_kazakh_in_latin_is_kazakh(text: str) -> None:
    assert is_kazakh_latin(text)
    assert ScriptLanguageDetector().detect(text) is Language.KK


@pytest.mark.parametrize(
    "text",
    [
        "Please find attached the contract signed by Aigerim Nurlanova.",
        "The quality request was approved by the bank in Almaty.",
        "Senior Analyst, Kaspi Bank, 2019–2023",
    ],
)
def test_english_stays_english(text: str) -> None:
    assert not is_kazakh_latin(text)
    assert ScriptLanguageDetector().detect(text) is Language.EN


def test_script() -> None:
    assert is_latin_script("Almaty q.")
    assert not is_latin_script("Банк: АО «Kaspi Bank»")


def test_analysis_reads_the_transliteration(analyzer: Analyzer) -> None:
    # The fake Kazakh model knows "Нұрлан Әбдіқадыров" in Cyrillic only.
    text = (
        "Şartqa Nūrlan Äbdıqadyrov qol qoidy, JSN 900101300126, tel. +7 701 123 45 67, "
        "e-mail n.abdikadyrov@example.kz. Mekenjaiy: Almaty qalasy, Abai dañğyly, 10 üi."
    )
    result = analyzer.analyze(build_text_document(text))
    found = {(e.entity_type, e.original_text) for e in result.entities}
    assert ("PERSON", "Nūrlan Äbdıqadyrov") in found
    assert ("KZ_IIN", "900101300126") in found
    assert ("EMAIL_ADDRESS", "n.abdikadyrov@example.kz") in found
    assert ("PHONE_NUMBER", "+7 701 123 45 67") in found
    assert any(t == "ADDRESS" and v.startswith("Almaty qalasy") for t, v in found)
    assert {e.language for e in result.entities} == {Language.KK}
