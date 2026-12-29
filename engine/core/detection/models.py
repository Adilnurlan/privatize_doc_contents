"""Detection results: what was found, where, by what, and its review state."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from engine.core.detection.entity_types import DEFAULT_ENTITY_TYPES, EntityType
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import DocumentFormat, DocumentIR, Language, SourceLocation

__all__ = [
    "AnalysisResult",
    "DetectedEntity",
    "DetectionMethod",
    "ProcessingWarning",
    "ReviewStatus",
]


class DetectionMethod(StrEnum):
    PATTERN = "pattern"  # regex only
    PATTERN_VALIDATED = "pattern_validated"  # regex plus checksum / parser validation
    CONTEXT = "context"  # document structure, e.g. a value in a column titled "ФИО"
    NER = "ner"  # statistical named-entity model
    PROPAGATED = "propagated"  # another occurrence of a value already detected
    MANUAL = "manual"  # added by a person during review


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ProcessingWarning(BaseModel):
    """A problem worth showing to the user. ``message`` must never contain document text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    # What the message counts and the pages it names, for a client that words the
    # warning in its own language (the message is English).
    count: int | None = Field(default=None, ge=0)
    pages: tuple[int, ...] | None = None
    block_id: str | None = None
    # Export is refused while a blocking warning stands, unless explicitly allowed
    # (content that cannot be inspected: embedded objects, macros).
    blocking: bool = False


class DetectedEntity(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    id: UUID = Field(default_factory=uuid4)
    entity_type: EntityType
    original_text: str = Field(repr=False, min_length=1)
    block_id: str
    start: int = Field(ge=0)  # block-relative, code points
    end: int  # exclusive
    score: float = Field(ge=0.0, le=1.0)
    language: Language
    location: SourceLocation
    detection_method: DetectionMethod
    recognizer: str
    suggested_replacement: str = ""
    status: ReviewStatus = ReviewStatus.PENDING
    replacement_override: str | None = None
    # Overlaps an entity of another type; the reviewer should look at both.
    conflict: bool = False
    # Found only by a language model, with no rule behind it (an organization without a
    # legal form): kept unless approved, whatever the pending policy (ADR 0012).
    suggestion: bool = False
    # The full value when this is one piece of it and the rest is in the next block or the
    # one before: "Тест»" of "ТОО «Ромашка Тест»" on two lines of a title page.
    whole_text: str | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def _check_span(self) -> Self:
        if self.end <= self.start:
            raise ValueError("entity end must be greater than start")
        if self.end - self.start != len(self.original_text):
            raise ValueError("entity span length does not match original_text")
        if self.location.block_id != self.block_id:
            raise ValueError("entity location points to a different block")
        return self

    @property
    def value(self) -> str:
        """What was found: the text here, or the value this is a piece of."""
        return self.whole_text or self.original_text

    @property
    def replacement(self) -> str:
        return self.replacement_override or self.suggested_replacement


class AnalysisResult(BaseModel):
    """Output of the analysis step. Contains original values: treat as sensitive."""

    model_config = ConfigDict(extra="forbid")

    # v2 (Phase 2): bound to the source file bytes and its format.
    schema_version: Literal[2] = 2
    document_id: UUID
    format: DocumentFormat = DocumentFormat.TEXT
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    engine_version: str
    nlp_models: dict[str, str] = Field(default_factory=dict)
    # Entity types the analysis looked for; export verification re-scans for these.
    entity_types: list[EntityType] = Field(default_factory=lambda: sorted(DEFAULT_ENTITY_TYPES))
    entities: list[DetectedEntity] = Field(default_factory=list)
    warnings: list[ProcessingWarning] = Field(default_factory=list)
    # Areas of pages a person painted over (PDF, image files): whatever is there goes.
    areas: list[PageArea] = Field(default_factory=list)

    def check_against(self, document: DocumentIR) -> None:
        """Raise if this analysis does not belong to ``document`` or spans are stale."""
        if document.format is not self.format:
            raise ValueError(
                f"analysis is for a {self.format.value} file, not {document.format.value}"
            )
        if document.source_sha256 != self.source_sha256:
            raise ValueError("analysis was produced for a different file (content changed)")
        for entity in self.entities:
            block = document.block(entity.block_id)
            if block.text[entity.start : entity.end] != entity.original_text:
                raise ValueError(f"entity {entity.id} does not match the document text")
