import datetime as dt

from engine.core.detection.birth_dates import (
    IIN_LINK_SCORE,
    IIN_RECOGNIZER,
    link_birth_dates,
    unlabelled_dates_warning,
)
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.document_ir.text_builder import build_text_document

TODAY = dt.date(2026, 12, 22)


def entity(
    document: DocumentIR,
    value: str,
    entity_type: str = "DATE_OF_BIRTH",
    method: DetectionMethod = DetectionMethod.PATTERN_VALIDATED,
) -> DetectedEntity:
    block = next(b for b in document.blocks if value in b.text)
    start = block.text.index(value)
    return DetectedEntity(
        entity_type=entity_type,
        original_text=value,
        block_id=block.id,
        start=start,
        end=start + len(value),
        score=0.8,
        language=Language.RU,
        location=document.location(block.id, start),
        detection_method=method,
        recognizer="test",
    )


def link(
    document: DocumentIR, entities: list[DetectedEntity], propagate: bool = True
) -> list[DetectedEntity]:
    return link_birth_dates(
        entities, document, lambda _b, _o: Language.RU, propagate=propagate, today=lambda: TODAY
    )


def added(result: list[DetectedEntity], before: list[DetectedEntity]) -> list[tuple[str, str]]:
    return [(e.original_text, e.recognizer) for e in result[len(before) :]]


def test_the_same_date_written_another_way_is_added() -> None:
    document = build_text_document(
        "Дата рождения: 12.08.1992.\n\nПовторно: 12 августа 1992 г. и 1992-08-12; 13.08.1992."
    )
    before = [entity(document, "12.08.1992")]
    result = link(document, before)
    assert added(result, before) == [
        ("12 августа 1992", "propagated:test"),
        ("1992-08-12", "propagated:test"),
    ]
    assert {e.detection_method for e in result[1:]} == {DetectionMethod.PROPAGATED}
    assert result[1].score == 0.76


def test_a_year_alone_is_never_spread() -> None:
    document = build_text_document("Отец 1960 г.р.\n\nВыручка 1960 тыс. тенге, 01.01.1960.")
    before = [entity(document, "1960", method=DetectionMethod.PATTERN)]
    assert link(document, before) == before


def test_spreading_follows_the_propagation_setting() -> None:
    document = build_text_document("Дата рождения: 12.08.1992.\n\nПовторно: 12 августа 1992 г.")
    before = [entity(document, "12.08.1992")]
    assert link(document, before, propagate=False) == before


def test_a_date_equal_to_an_iin_birth_date_is_a_date_of_birth() -> None:
    document = build_text_document(
        "Ким Виталий Олегович, 07.02.1983, ИИН 830207350400.\n\nСеминар 07.02.1984."
    )
    before = [entity(document, "830207350400", "KZ_IIN")]
    result = link(document, before, propagate=False)  # linked whatever the setting
    (date,) = result[1:]
    assert (date.original_text, date.recognizer) == ("07.02.1983", IIN_RECOGNIZER)
    assert (date.detection_method, date.score) == (DetectionMethod.CONTEXT, IIN_LINK_SCORE)


def test_an_iin_that_lost_its_leading_zero_is_linked_too() -> None:
    # 010221503368: born 2001-02-21, stored as a number without its zero.
    document = build_text_document("10221503368\n\n21.02.2001")
    before = [entity(document, "10221503368", "KZ_IIN")]
    assert added(link(document, before), before) == [("21.02.2001", IIN_RECOGNIZER)]


def test_an_invalid_iin_links_nothing() -> None:
    document = build_text_document("ИИН 830207350401 (опечатка), 07.02.1983")
    before = [entity(document, "830207350401", "KZ_IIN", DetectionMethod.PATTERN)]
    assert link(document, before) == before


def test_dates_already_covered_are_left_alone() -> None:
    document = build_text_document("Дата рождения: 12.08.1992.\n\nПротокол от 12.08.1992")
    first = entity(document, "12.08.1992")
    block = document.blocks[1]
    start = block.text.index("12.08.1992")
    covering = first.model_copy(
        update={
            "entity_type": "PERSON",
            "block_id": block.id,
            "location": document.location(block.id, start),
            "start": start,
            "end": start + 10,
        }
    )
    before = [first, covering]
    assert link(document, before) == before


def test_unlabelled_dates_are_counted_not_shown() -> None:
    document = build_text_document("Дата рождения: 12.08.1992, договор от 01.09.2015 и 02.09.2015.")
    warning = unlabelled_dates_warning([entity(document, "12.08.1992")], document)
    assert warning is not None
    assert warning.code == "dates_without_birth_label"
    assert warning.message.startswith("2 date(s)")
    assert "2015" not in warning.message
    assert unlabelled_dates_warning([], build_text_document("Без дат.")) is None


def test_either_reading_of_a_slash_date_is_the_same_date() -> None:
    document = build_text_document(
        "DOB: 05/06/1979.\n\nCopy: 5 June 1979, May 6, 1979; also 7 June 1979."
    )
    before = [entity(document, "05/06/1979")]
    assert [text for text, _ in added(link(document, before), before)] == [
        "5 June 1979",
        "May 6, 1979",
    ]
    # And the other way round: a written-out date of birth links an ambiguous copy.
    document = build_text_document("DOB: 5 June 1979.\n\nCopy: 05/06/1979")
    before = [entity(document, "5 June 1979")]
    assert [text for text, _ in added(link(document, before), before)] == ["05/06/1979"]


def test_dates_inside_other_detections_are_not_counted_as_unlabelled() -> None:
    text = "Дата рождения: 12.03.1998. Тел.: 8 (7172) 12-03-98."
    document = build_text_document(text)
    phone = entity(document, "8 (7172) 12-03-98", entity_type="PHONE_NUMBER")
    assert unlabelled_dates_warning([entity(document, "12.03.1998"), phone], document) is None
