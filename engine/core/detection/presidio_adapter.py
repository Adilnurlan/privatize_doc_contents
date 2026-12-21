"""The only place where Presidio result types are converted into engine models."""

from __future__ import annotations

from presidio_analyzer import RecognizerResult

from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import DocumentIR, Language, TextBlock
from engine.recognizers.base import DETECTION_METHOD_KEY

__all__ = ["to_entity"]


def to_entity(
    result: RecognizerResult,
    *,
    document: DocumentIR,
    block: TextBlock,
    offset: int,
    language: Language,
) -> DetectedEntity:
    """Convert a result for ``block.text[offset:]`` into a block-relative entity."""
    metadata = result.recognition_metadata or {}
    start, end = offset + result.start, offset + result.end
    return DetectedEntity(
        entity_type=result.entity_type,
        original_text=block.text[start:end],
        block_id=block.id,
        start=start,
        end=end,
        score=round(float(result.score), 4),
        language=language,
        location=document.location(block.id, start),
        detection_method=DetectionMethod(metadata.get(DETECTION_METHOD_KEY, DetectionMethod.NER)),
        recognizer=str(metadata.get(RecognizerResult.RECOGNIZER_NAME_KEY, "unknown")),
    )
