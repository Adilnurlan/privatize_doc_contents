from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.detection.propagation import propagate
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document

TEXT = (
    "Договор подписал Айдар Сейтов.\n\n"
    "Айдар Сейтов обязуется оплатить. Позвоните Айдару.\n\n"
    "Роза — подпись. Цветок роза. Email: A@B.KZ, повтор a@b.kz"
)
DOC = build_text_document(TEXT)


def source(value: str, entity_type: str = "PERSON") -> DetectedEntity:
    block = DOC.blocks[0] if value in DOC.blocks[0].text else DOC.blocks[2]
    start = block.text.index(value)
    return DetectedEntity(
        entity_type=entity_type,
        original_text=value,
        block_id=block.id,
        start=start,
        end=start + len(value),
        score=0.8,
        language=Language.RU,
        location=DOC.location(block.id, start),
        detection_method=DetectionMethod.NER,
        recognizer="spacy:test",
    )


def run(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    return propagate(entities, DOC, lambda _block, _offset: Language.RU)


def test_repetitions_are_added_with_propagated_method() -> None:
    result = run([source("Айдар Сейтов")])
    added = [e for e in result if e.detection_method is DetectionMethod.PROPAGATED]
    assert [(e.block_id, e.original_text) for e in added] == [("b2", "Айдар Сейтов")]
    assert added[0].recognizer == "propagated:spacy:test"
    assert added[0].score == 0.76
    assert DOC.block("b2").text[added[0].start : added[0].end] == "Айдар Сейтов"


def test_word_boundaries_and_case_for_names() -> None:
    result = run([source("Айдар"), source("Роза")])
    added = [(e.block_id, e.original_text) for e in result[2:]]
    # "Айдару" is another word form, not matched; lower-case "роза" is not the name.
    assert added == [("b2", "Айдар")]


def test_emails_are_case_insensitive() -> None:
    result = run([source("A@B.KZ", "EMAIL_ADDRESS")])
    assert [e.original_text for e in result[1:]] == ["a@b.kz"]


def test_short_values_are_not_propagated() -> None:
    entities = [source("Ай")]
    assert run(entities) == entities
