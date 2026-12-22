import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.detection.table_hints import column_hints, normalize_header
from engine.core.document_ir.models import DocumentIR, Language
from engine.parsers.base import SourceFile
from engine.parsers.delimited import CsvParser


def csv(text: str) -> DocumentIR:
    return CsvParser().parse(SourceFile("a.csv", text.encode())).document


def hints(
    text: str, types: tuple[str, ...] = ("PERSON", "KZ_IIN", "EMAIL_ADDRESS")
) -> list[DetectedEntity]:
    return column_hints(csv(text), types, lambda block: Language.RU)


@pytest.mark.parametrize(
    ("header", "normalized"),
    [
        ("Ф.И.О.", "фио"),
        ("ФИО:", "фио"),
        (" E-mail ", "e-mail"),
        ("Моб. телефон", "моб телефон"),
        ("Аты-жөні", "аты-жөні"),
        ("Отчёство", "отчество"),
    ],
)
def test_header_normalization(header: str, normalized: str) -> None:
    assert normalize_header(header) == normalized


def test_values_under_known_headers_become_candidates() -> None:
    found = hints("Ф.И.О.;ИИН;Сумма;E-mail\nСапарова Айгерим;951212387790;150000;a@b.kz\n-;н/д;;\n")
    assert sorted((h.entity_type, h.original_text, h.block_id) for h in found) == [
        ("EMAIL_ADDRESS", "a@b.kz", "r2c4"),
        ("KZ_IIN", "951212387790", "r2c2"),  # bad checksum: still a candidate
        ("PERSON", "Сапарова Айгерим", "r2c1"),
    ]
    assert {h.detection_method for h in found} == {DetectionMethod.CONTEXT}
    assert {h.score for h in found} == {0.6}


def test_headers_must_match_exactly() -> None:
    assert hints("Наименование товара;Name of product\nСтол;Chair\n") == []


def test_only_selected_types_are_hinted() -> None:
    assert hints("ФИО;ИИН\nИванов;900101300126\n", types=("KZ_IIN",))[0].entity_type == "KZ_IIN"
    assert len(hints("ФИО;ИИН\nИванов;900101300126\n", types=("KZ_IIN",))) == 1


def test_header_row_itself_is_not_a_candidate() -> None:
    assert [h.block_id for h in hints("ФИО\nИванов\n")] == ["r2c1"]


def test_analyzer_uses_hints_and_can_switch_them_off() -> None:
    text = "ФИО;Город\nКим;Алматы\n"
    on = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
    off = Analyzer(
        EngineSettings(ner_languages=frozenset(), column_hints=False), kazakh_ner_factory=None
    )
    # "Ким" alone is invisible to every recognizer; the header makes it a candidate.
    assert [e.original_text for e in on.analyze(csv(text)).entities] == ["Ким"]
    assert off.analyze(csv(text)).entities == []


def test_repeated_cells_are_analyzed_once(monkeypatch: pytest.MonkeyPatch) -> None:
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
    calls = 0
    original = analyzer.engine.analyze

    def counting(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(analyzer.engine, "analyze", counting)
    rows = "".join(f"Алматы;+7 701 123 45 6{i % 2}\n" for i in range(50))
    result = analyzer.analyze(csv("Город;Телефон\n" + rows))
    assert calls == 5  # two headers, one city, two distinct phone numbers
    assert len([e for e in result.entities if e.entity_type == "PHONE_NUMBER"]) == 50


def test_header_row_can_be_below_a_caption() -> None:
    found = hints("Список сотрудников;\nФИО;Отдел\nОмаров Тимур;IT\n")
    assert [(h.original_text, h.block_id) for h in found] == [("Омаров Тимур", "r3c1")]


def test_header_is_searched_only_in_the_first_rows() -> None:
    rows = "".join(f"строка {i};\n" for i in range(12))
    assert hints(rows + "ФИО;\nОмаров Тимур;\n") == []


def test_author_blocks_become_person_candidates() -> None:
    from engine.core.detection.table_hints import author_hints
    from engine.core.document_ir.models import BlockKind, TextBlock

    document = DocumentIR(
        source_sha256="0" * 64,
        blocks=(
            TextBlock(id="core#creator", kind=BlockKind.AUTHOR, text=" Ivan Ivanov "),
            TextBlock(id="x", kind=BlockKind.AUTHOR, text="-"),
            TextBlock(id="p", text="Ivan Ivanov"),
        ),
    )
    found = author_hints(document, ["PERSON"], lambda block: Language.EN)
    assert [(h.block_id, h.original_text, h.start) for h in found] == [
        ("core#creator", "Ivan Ivanov", 1)
    ]
    assert author_hints(document, ["EMAIL_ADDRESS"], lambda block: Language.EN) == []


BANK_TYPES = ("KZ_IIN", "KZ_BIN", "KZ_IBAN", "PAYMENT_CARD")


def test_bank_columns_become_candidates() -> None:
    found = hints(
        "ИИК;БИН;Номер карты;БИК\n"
        "KZ89998KZT0000012346;170540005617;4111 1111 1111 1112;PRMRKZKA\n"
        "-;н/д;;\n",
        types=BANK_TYPES,
    )
    # Broken checksums are candidates; BIC is not asked for; "-" is not plausible.
    assert sorted((h.entity_type, h.block_id) for h in found) == [
        ("KZ_BIN", "r2c2"),
        ("KZ_IBAN", "r2c1"),
        ("PAYMENT_CARD", "r2c3"),
    ]


def test_bic_column_when_asked_for() -> None:
    found = hints("БИК банка\nPRMRKZKA\nAO Bank\n", types=("BIC",))
    assert [(h.entity_type, h.original_text) for h in found] == [("BIC", "PRMRKZKA")]


@pytest.mark.parametrize("header", ["ИИН/БИН", "БИН/ИИН", "ЖСН/БСН", "IIN/BIN"])
def test_mixed_identifier_column_is_typed_per_value(header: str) -> None:
    found = hints(f"{header}\n900101300123\n170540005617\n", types=BANK_TYPES)
    assert sorted((h.block_id, h.entity_type) for h in found) == [
        ("r2c1", "KZ_IIN"),
        ("r3c1", "KZ_BIN"),
    ]
    only_iins = hints(f"{header}\n900101300123\n170540005617\n", types=("KZ_IIN",))
    assert [(h.block_id, h.entity_type) for h in only_iins] == [("r2c1", "KZ_IIN")]


def test_no_keyword_belongs_to_two_types() -> None:
    from engine.core.detection.table_hints import (
        _NORMALIZED_KEYWORDS,
        _NORMALIZED_MIXED,
    )

    seen: dict[str, str] = {}
    for entity_type, keywords in _NORMALIZED_KEYWORDS.items():
        for keyword in keywords:
            assert keyword not in seen, (keyword, seen.get(keyword), entity_type)
            assert keyword not in _NORMALIZED_MIXED, keyword
            seen[keyword] = entity_type
