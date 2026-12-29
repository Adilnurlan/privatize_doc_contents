import pytest

from engine.config import EngineSettings
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.conflicts import resolve_conflicts
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document

TEXT = "Иванов Иван Иванович, ivan.petrov@mail.kz, ИИН 900101300126"
DOC = build_text_document(TEXT)


def entity(
    value: str,
    entity_type: str,
    method: DetectionMethod,
    score: float = 0.8,
    occurrence: int = 0,
) -> DetectedEntity:
    start = -1
    for _ in range(occurrence + 1):
        start = TEXT.index(value, start + 1)
    return DetectedEntity(
        entity_type=entity_type,
        original_text=value,
        block_id="b1",
        start=start,
        end=start + len(value),
        score=score,
        language=Language.RU,
        location=DOC.location("b1", start),
        detection_method=method,
        recognizer=f"{method.value}-rec",
    )


def spans(entities: list[DetectedEntity]) -> list[tuple[str, str, bool]]:
    return sorted((e.entity_type, e.original_text, e.conflict) for e in entities)


def test_the_whole_value_outlives_the_pieces_a_model_tagged() -> None:
    whole = entity("Иванов Иван", "PERSON", DetectionMethod.PROPAGATED, 0.8)
    whole = whole.model_copy(update={"whole_text": "Иванов Иван Петрович"})
    piece = entity("Иван", "PERSON", DetectionMethod.NER, 0.9, occurrence=1)
    [merged] = resolve_conflicts([whole, piece], DOC)
    assert (merged.original_text, merged.whole_text) == ("Иванов Иван", "Иванов Иван Петрович")
    longer = entity("Иван Иванович", "PERSON", DetectionMethod.NER, 0.9)
    [merged] = resolve_conflicts([whole, longer], DOC)
    assert (merged.original_text, merged.whole_text) == ("Иванов Иван Иванович", None)


def test_same_type_overlaps_are_merged_into_union() -> None:
    resolved = resolve_conflicts(
        [
            entity("Иванов Иван", "PERSON", DetectionMethod.NER, 0.85),
            entity("Иван Иванович", "PERSON", DetectionMethod.PATTERN, 0.6),
        ],
        DOC,
    )
    assert spans(resolved) == [("PERSON", "Иванов Иван Иванович", False)]
    (merged,) = resolved
    assert merged.score == 0.85
    assert merged.detection_method is DetectionMethod.PATTERN
    assert merged.recognizer == "ner-rec+pattern-rec"
    assert merged.location.column == 1


def test_adjacent_person_spans_are_joined() -> None:
    resolved = resolve_conflicts(
        [
            entity("Иванов", "PERSON", DetectionMethod.NER),
            entity("Иван Иванович", "PERSON", DetectionMethod.NER),
        ],
        DOC,
    )
    assert spans(resolved) == [("PERSON", "Иванов Иван Иванович", False)]


def test_adjacent_entities_of_other_types_are_not_joined() -> None:
    entities = [
        entity("Иванов", "PERSON", DetectionMethod.NER),
        entity("Иван", "ORG", DetectionMethod.NER, occurrence=1),
    ]
    assert len(resolve_conflicts(entities, DOC)) == 2


def test_validated_pattern_wins_over_contained_ner() -> None:
    resolved = resolve_conflicts(
        [
            entity("ivan.petrov@mail.kz", "EMAIL_ADDRESS", DetectionMethod.PATTERN_VALIDATED, 1.0),
            entity("ivan.petrov", "PERSON", DetectionMethod.NER, 0.85),
        ],
        DOC,
    )
    assert spans(resolved) == [("EMAIL_ADDRESS", "ivan.petrov@mail.kz", False)]


def test_partial_overlap_of_different_types_is_flagged() -> None:
    resolved = resolve_conflicts(
        [
            entity("ИИН 9001", "INTERNAL_ID", DetectionMethod.PATTERN, 0.5),
            entity("900101300126", "KZ_IIN", DetectionMethod.PATTERN_VALIDATED, 1.0),
        ],
        DOC,
    )
    assert spans(resolved) == [
        ("INTERNAL_ID", "ИИН 9001", True),
        ("KZ_IIN", "900101300126", True),
    ]


def test_higher_priority_inside_lower_priority_is_flagged_not_dropped() -> None:
    resolved = resolve_conflicts(
        [
            entity("ivan.petrov@mail.kz, ИИН", "ORG", DetectionMethod.NER, 0.9),
            entity("ivan.petrov@mail.kz", "EMAIL_ADDRESS", DetectionMethod.PATTERN_VALIDATED, 1.0),
        ],
        DOC,
    )
    assert {e.conflict for e in resolved} == {True}
    assert len(resolved) == 2


def test_non_overlapping_entities_untouched() -> None:
    entities = [
        entity("Иванов", "PERSON", DetectionMethod.NER),
        entity("900101300126", "KZ_IIN", DetectionMethod.PATTERN_VALIDATED),
    ]
    assert spans(resolve_conflicts(entities, DOC)) == spans(entities)


def test_same_span_from_weaker_method_is_dropped() -> None:
    # The Kazakh NER model tags a validated IIN as PERSON: the validated IIN wins.
    resolved = resolve_conflicts(
        [
            entity("900101300126", "KZ_IIN", DetectionMethod.PATTERN_VALIDATED, 1.0),
            entity("900101300126", "PERSON", DetectionMethod.NER, 0.74),
        ],
        DOC,
    )
    assert spans(resolved) == [("KZ_IIN", "900101300126", False)]


def test_same_span_from_same_method_is_a_conflict() -> None:
    resolved = resolve_conflicts(
        [
            entity("Иванов", "PERSON", DetectionMethod.NER, 0.9),
            entity("Иванов", "LOCATION", DetectionMethod.NER, 0.6),
        ],
        DOC,
    )
    assert spans(resolved) == [("LOCATION", "Иванов", True), ("PERSON", "Иванов", True)]


def test_a_name_before_a_street_is_given_back_to_the_person() -> None:
    text = "Жалға алушы Нұрланова Айгүл Сәтбаев көшесі 22-үйде тұрады. Мұхтар Әуезов көшесі 22."
    document = build_text_document(text)

    def found(value: str, entity_type: str, method: DetectionMethod) -> DetectedEntity:
        start = text.index(value)
        return DetectedEntity(
            entity_type=entity_type,
            original_text=value,
            block_id="b1",
            start=start,
            end=start + len(value),
            score=0.85,
            language=Language.KK,
            location=document.location("b1", start),
            detection_method=method,
            recognizer="test",
        )

    resolved = resolve_conflicts(
        [
            found("Нұрланова Айгүл", "PERSON", DetectionMethod.NER),
            found(
                "Нұрланова Айгүл Сәтбаев көшесі 22-үйде",
                "ADDRESS",
                DetectionMethod.PATTERN_VALIDATED,
            ),
            found("Мұхтар Әуезов", "PERSON", DetectionMethod.NER),
            found("Мұхтар Әуезов көшесі 22", "ADDRESS", DetectionMethod.PATTERN_VALIDATED),
        ],
        document,
    )
    # The rest after the name is an address of its own; "көшесі 22" is none, so the
    # street named after a person stays whole and the name inside it goes.
    assert spans(resolved) == [
        ("ADDRESS", "Мұхтар Әуезов көшесі 22", False),
        ("ADDRESS", "Сәтбаев көшесі 22-үйде", False),
        ("PERSON", "Нұрланова Айгүл", False),
    ]
    trimmed = next(e for e in resolved if e.original_text == "Сәтбаев көшесі 22-үйде")
    assert text[trimmed.start : trimmed.end] == trimmed.original_text


def test_many_values_in_one_block_take_linear_time() -> None:
    import time

    text = " ".join(f"+7 701 {1000000 + i}" for i in range(5000))
    doc = build_text_document(text)
    entities = []
    start = 0
    for i in range(5000):
        value = f"+7 701 {1000000 + i}"
        start = text.index(value, start)
        entities.append(
            DetectedEntity(
                entity_type="PHONE_NUMBER" if i % 2 else "PERSON",
                original_text=value,
                block_id="b1",
                start=start,
                end=start + len(value),
                score=0.8,
                language=Language.RU,
                location=doc.location("b1", start),
                detection_method=DetectionMethod.PATTERN,
                recognizer="test",
            )
        )
        start += len(value)
    began = time.perf_counter()
    resolved = resolve_conflicts(entities, doc)
    assert time.perf_counter() - began < 2.0
    assert len(resolved) == 5000
    assert not any(e.conflict for e in resolved)


def test_a_chain_of_overlaps_merges_into_one() -> None:
    a = entity("Иванов Иван", "PERSON", DetectionMethod.NER)
    b = entity("Иван Иванович", "PERSON", DetectionMethod.NER)
    c = entity("Иванович, ivan", "PERSON", DetectionMethod.NER)
    assert spans(resolve_conflicts([c, a, b], DOC)) == [
        ("PERSON", "Иванов Иван Иванович, ivan", False)
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # "AB" and "АО" are legal forms of organizations, and letters of plates.
        ("Госномер 123 AB 02", [("VEHICLE_PLATE", "123 AB 02")]),
        ("Госномер 123 АО 02", [("VEHICLE_PLATE", "123 АО 02")]),
        (
            "Перевозчик: Volvo Cars AB, госномер 123 AB 02",
            [("ORGANIZATION", "Volvo Cars AB"), ("VEHICLE_PLATE", "123 AB 02")],
        ),
        (
            "ТОО «Ромашка» 123 ABC 02",
            [("ORGANIZATION", "ТОО «Ромашка»"), ("VEHICLE_PLATE", "123 ABC 02")],
        ),
    ],
)
def test_the_letters_of_a_plate_are_no_legal_form(
    text: str, expected: list[tuple[str, str]]
) -> None:
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
    entities = analyzer.analyze(build_text_document(text)).entities
    assert [(e.entity_type, e.original_text) for e in entities] == expected
    assert not any(e.conflict for e in entities)
