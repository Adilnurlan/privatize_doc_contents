"""Request and response bodies of the local API (``/api/v1``)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.models import DetectedEntity, ProcessingWarning, ReviewStatus
from engine.core.document_ir.layout import PageArea
from engine.core.document_ir.models import BlockKind, BlockOrigin, DocumentFormat
from engine.models.registry import ModelState
from engine.storage.mappings import DEFAULT_DAYS, MAX_DAYS

__all__ = [
    "AnalyzeRequest",
    "AreasRequest",
    "AreasView",
    "BlockView",
    "Decision",
    "DecisionsRequest",
    "DecisionsResult",
    "DeletedView",
    "DocumentView",
    "EntitiesView",
    "ErrorView",
    "ExportToMemoryRequest",
    "HealthView",
    "JobAccepted",
    "JobView",
    "LayoutView",
    "ManualEntityRequest",
    "MappingView",
    "MappingsView",
    "PagePictureView",
    "PageSizeView",
    "PlaceView",
    "PlacesRequest",
    "PlacesView",
    "ProcessRequest",
    "RedactRequest",
    "RestoreRequest",
    "RestoreView",
    "UploadOptions",
]

# Each area is checked against its page after an export: more would never be drawn by hand.
MAX_AREAS = 2000
# The window shows no more places of a search than this.
MAX_SPANS = 2000

Path = Annotated[str, Field(min_length=1, max_length=4096, description="An absolute path")]
EntityType = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{1,40}$")]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Detection(_Request):
    entities: list[EntityType] | None = Field(default=None, max_length=64)
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    allow_degraded: bool = False


class AnalyzeRequest(_Detection):
    path: Path


class UploadOptions(_Detection):
    """What comes with a file sent by a browser (ADR 0043), in the ``X-Document`` header.
    The name is for display and for the format only: it is never used as a path."""

    name: str = Field(max_length=255, pattern=r"^[^\x00-\x1f\x7f/\\]+$")


class _Export(_Request):
    mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER
    allow_unsupported: bool = False
    # Keep what the placeholders stand for in the encrypted store (placeholder mode).
    save_mapping: bool = False
    mapping_days: int = Field(default=DEFAULT_DAYS, ge=1, le=MAX_DAYS)


class _ToFile(_Export):
    output_path: Path
    overwrite: bool = False


class _Reviewed(_Export):
    document_id: UUID
    pending: PendingPolicy = PendingPolicy.REDACT


class RedactRequest(_Reviewed, _ToFile):
    """Export a reviewed document to a file on disk."""


class ExportToMemoryRequest(_Reviewed):
    """Export a reviewed document for a browser to fetch (ADR 0043)."""


class ProcessRequest(_ToFile, _Detection):
    """Analyze and export in one job, without review: every detection is replaced."""

    path: Path


class Scope(StrEnum):
    ONE = "one"
    EVERYWHERE = "everywhere"  # every pending occurrence of the same value


class Decision(_Request):
    entity_id: UUID
    status: ReviewStatus
    replacement: str | None = Field(default=None, max_length=200)
    scope: Scope = Scope.EVERYWHERE


class DecisionsRequest(_Request):
    decisions: list[Decision] = Field(min_length=1, max_length=10_000)


class DecisionsResult(BaseModel):
    changed: int


class ManualEntityRequest(_Request):
    value: str = Field(min_length=1, max_length=5000)  # up to a clause of a contract
    entity_type: EntityType


class ManualEntityResult(BaseModel):
    added: int


class PageSizeView(BaseModel):
    """A page as shown: points for a PDF, pixels for an image."""

    width: float
    height: float


class PlaceView(BaseModel):
    """One line of a value on a page: shares of the page as shown, from its top left."""

    page: int
    x: float
    y: float
    width: float
    height: float


class LayoutView(BaseModel):
    pages: list[PageSizeView]  # empty for a format without pages
    # By detection id. A value outside the page text (a comment, the title) has none.
    places: dict[UUID, list[PlaceView]]


class TextSpan(_Request):
    """Characters ``start`` to ``end`` of a block's text, as in ``DetectedEntity``."""

    block_id: str = Field(min_length=1, max_length=200)
    start: int = Field(ge=0)
    end: int = Field(ge=0)


class PlacesRequest(_Request):
    spans: list[TextSpan] = Field(max_length=MAX_SPANS)


class PlacesView(BaseModel):
    """For each span asked about, in the same order. Text outside the pages has none."""

    places: list[list[PlaceView]]


class PagePictureView(BaseModel):
    media_type: str
    data: str  # base64


class AreasRequest(_Request):
    areas: list[PageArea] = Field(max_length=MAX_AREAS)


class AreasView(BaseModel):
    areas: list[PageArea]


class ErrorView(BaseModel):
    code: str
    message: str


class JobAccepted(BaseModel):
    job_id: UUID
    document_id: UUID


class JobView(BaseModel):
    id: UUID
    kind: str
    status: str
    stage: str
    document_id: UUID
    error: ErrorView | None = None
    verified: bool | None = None
    written: bool | None = None
    mapping_id: UUID | None = None


class DocumentView(BaseModel):
    """A document's state and counts. ``name`` is the file name, for the client's own
    display; the API never logs it."""

    id: UUID
    name: str
    status: str
    format: DocumentFormat | None = None
    size: int | None = None
    entity_types: list[str] = []
    found: dict[str, int] = {}
    pending: int = 0
    suggestions: int = 0
    warnings: list[ProcessingWarning] = []
    has_report: bool = False
    # An output for a browser to fetch, of the review as it is now (ADR 0043).


class EntitiesView(BaseModel):
    entities: list[DetectedEntity]


class BlockView(BaseModel):
    id: str
    kind: BlockKind
    text: str
    origin: BlockOrigin


class BlocksView(BaseModel):
    blocks: list[BlockView]


class ModelsView(BaseModel):
    """The models outside the engine's packages (the model pack, ADR 0027), each
    ``verified``, ``missing`` or ``damaged``."""

    # XLM-R NER (Kazakh and Russian names): without it analysis is refused
    # (model_missing) unless degraded results are asked for.
    ner: ModelState
    # The OCR models; OCR also needs the Tesseract program (``tesseract``).
    ocr: ModelState
    tesseract: bool


class HealthView(BaseModel):
    status: str
    version: str
    offline: bool
    formats: list[DocumentFormat]
    entity_types: list[str]
    default_entity_types: list[str]
    # Where the storage key is kept: "keychain", or "file" (tests only).
    key_store: str
    # Network attempts the in-process guard refused since start, by kind
    # (connect, datagram, lookup); never any address. Expected empty.
    network_attempts: dict[str, int]
    # True when the operating system's sandbox closes the network for the whole
    # engine process (macOS sandbox-exec with the engine profile).
    sandboxed: bool
    models: ModelsView


class MappingView(BaseModel):
    """A saved mapping. ``name`` (the document's file name) is empty when the mapping
    cannot be read: its key is gone."""

    id: UUID
    name: str
    created: datetime
    expires: datetime
    readable: bool
    placeholders: int


class MappingsView(BaseModel):
    mappings: list[MappingView]


class RestoreRequest(_Request):
    # An AI service's answer that carries the placeholders.
    text: str = Field(min_length=1, max_length=400_000)


class RestoreView(BaseModel):
    text: str
    restored: int
    unknown: list[str]
    several_forms: int


class DeletedView(BaseModel):
    deleted: int
