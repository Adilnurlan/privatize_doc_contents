from uuid import uuid4

import pytest
from pydantic import ValidationError

from engine.core.detection.models import (
    AnalysisResult,
    DetectedEntity,
    DetectionMethod,
    ReviewStatus,
)
from engine.core.document_ir.models import DocumentFormat, Language, SourceLocation
from engine.core.document_ir.text_builder import build_text_document

TEXT = "Контакт: Асель, тел. +7 701 123 45 67"


def make_entity(**overrides: object) -> DetectedEntity:
    start = TEXT.index("+7")
    values: dict[str, object] = {
        "entity_type": "PHONE_NUMBER",
        "original_text": TEXT[start:],
        "block_id": "b1",
        "start": start,
        "end": len(TEXT),
        "score": 0.9,
        "language": Language.RU,
        "location": SourceLocation(block_id="b1", line=1, column=start + 1),
        "detection_method": DetectionMethod.PATTERN_VALIDATED,
        "recognizer": "PhoneRecognizer",
    }
    values.update(overrides)
    return DetectedEntity.model_validate(values)


def test_defaults_to_pending_review() -> None:
    assert make_entity().status is ReviewStatus.PENDING


def test_repr_hides_original_text() -> None:
    assert "701 123" not in repr(make_entity())


@pytest.mark.parametrize(
    "overrides",
    [
        {"end": 5, "start": 5},
        {"end": 10},  # length mismatch with original_text
        {"score": 1.5},
        {"entity_type": "phone"},
        {"original_text": ""},
        {"location": SourceLocation(block_id="b2")},
    ],
)
def test_invalid_entities_are_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_entity(**overrides)


def test_custom_entity_types_are_allowed() -> None:
    assert make_entity(entity_type="INTERNAL_PROJECT").entity_type == "INTERNAL_PROJECT"


def test_replacement_override_wins() -> None:
    entity = make_entity(suggested_replacement="[PHONE_NUMBER_001]")
    assert entity.replacement == "[PHONE_NUMBER_001]"
    entity.replacement_override = "[CONTACT]"
    assert entity.replacement == "[CONTACT]"


def test_analysis_detects_stale_spans_and_other_documents() -> None:
    doc = build_text_document(TEXT)
    analysis = AnalysisResult(
        document_id=doc.id,
        source_sha256=doc.source_sha256,
        engine_version="test",
        entities=[make_entity()],
    )
    analysis.check_against(doc)

    other = build_text_document(TEXT + " ")
    with pytest.raises(ValueError, match="different file"):
        analysis.check_against(other)

    as_csv = build_text_document(TEXT, document_format=DocumentFormat.CSV)
    with pytest.raises(ValueError, match="for a text file, not csv"):
        analysis.check_against(as_csv)

    shifted = analysis.model_copy(
        update={"entities": [make_entity(start=0, end=len(TEXT) - TEXT.index("+7"))]}
    )
    with pytest.raises(ValueError, match="does not match"):
        shifted.check_against(doc)


def test_analysis_round_trips_through_json() -> None:
    doc = build_text_document(TEXT)
    analysis = AnalysisResult(
        document_id=doc.id,
        source_sha256=doc.source_sha256,
        engine_version="test",
        entities=[make_entity(id=uuid4())],
    )
    assert AnalysisResult.model_validate_json(analysis.model_dump_json()) == analysis
