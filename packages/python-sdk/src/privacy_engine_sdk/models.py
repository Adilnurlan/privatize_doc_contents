"""What the engine answers, as frozen dataclasses.

Fields the SDK does not know are ignored, so an older SDK keeps working with a newer
engine. Fields that can hold a document's text (an entity's original value, a block's
text, a sheet name, a file name) are left out of ``repr``: printing a model does not
print what the document says.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as _field
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import uuid4

__all__ = [
    "Block",
    "BlockOrigin",
    "Decision",
    "DocumentInfo",
    "Entity",
    "ErrorInfo",
    "ExportResult",
    "Health",
    "Job",
    "Location",
    "Mode",
    "Models",
    "PageArea",
    "PageSize",
    "Pending",
    "Place",
    "ProcessingWarning",
    "Report",
    "Restored",
    "Review",
    "SavedMapping",
    "Scope",
]

JSON = Mapping[str, Any]


class Mode(str, Enum):
    """How replaced values are written."""

    PLACEHOLDER = "placeholder"  # "[PERSON_001]", the same value always the same
    BLACKOUT = "blackout"  # removed for good


class Pending(str, Enum):
    """What happens at export to detections nobody reviewed."""

    REDACT = "redact"  # replaced, as if approved (the default)
    FAIL = "fail"  # the export is refused until every detection is reviewed


class Review(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Scope(str, Enum):
    ONE = "one"
    EVERYWHERE = "everywhere"  # every pending occurrence of the same value


def _tuple(value: Any) -> tuple[Any, ...]:
    return tuple(value) if value is not None else ()


def _optional_tuple(value: Any) -> tuple[int, ...] | None:
    return tuple(value) if value is not None else None


@dataclass(frozen=True)
class ErrorInfo:
    code: str
    message: str

    @classmethod
    def from_json(cls, data: JSON) -> ErrorInfo:
        return cls(code=data["code"], message=data.get("message", ""))


@dataclass(frozen=True)
class Models:
    """The models outside the engine's packages: each ``verified``, ``missing`` or
    ``damaged``. Without ``ner`` the engine refuses analysis (``ModelMissing``)."""

    ner: str  # XLM-R: Kazakh and Russian names
    ocr: str  # the OCR models
    tesseract: bool  # the OCR program is installed

    @classmethod
    def from_json(cls, data: JSON | None) -> Models:
        data = data or {}
        return cls(
            ner=data.get("ner", "missing"),
            ocr=data.get("ocr", "missing"),
            tesseract=bool(data.get("tesseract", False)),
        )


@dataclass(frozen=True)
class Health:
    status: str
    version: str
    offline: bool  # the engine's in-process network guard is on
    formats: tuple[str, ...]
    entity_types: tuple[str, ...]
    default_entity_types: tuple[str, ...]
    key_store: str
    # Network attempts the guard refused since the engine started, by kind. Expected
    # empty.
    network_attempts: Mapping[str, int]
    # The operating system's sandbox closes the network for the engine (macOS).
    sandboxed: bool
    models: Models

    @classmethod
    def from_json(cls, data: JSON) -> Health:
        return cls(
            status=data["status"],
            version=data["version"],
            offline=data["offline"],
            formats=_tuple(data.get("formats")),
            entity_types=_tuple(data.get("entity_types")),
            default_entity_types=_tuple(data.get("default_entity_types")),
            key_store=data.get("key_store", ""),
            network_attempts=dict(data.get("network_attempts") or {}),
            sandboxed=bool(data.get("sandboxed", False)),
            models=Models.from_json(data.get("models")),
        )


@dataclass(frozen=True)
class Job:
    id: str
    kind: str  # analyze, redact, process
    status: str  # queued, running, succeeded, failed
    stage: str
    document_id: str
    error: ErrorInfo | None = None
    verified: bool | None = None
    written: bool | None = None
    mapping_id: str | None = None

    @property
    def done(self) -> bool:
        return self.status in ("succeeded", "failed")

    @property
    def succeeded(self) -> bool:
        return self.status == "succeeded"

    @classmethod
    def from_json(cls, data: JSON) -> Job:
        error = data.get("error")
        return cls(
            id=data["id"],
            kind=data["kind"],
            status=data["status"],
            stage=data.get("stage", ""),
            document_id=data["document_id"],
            error=ErrorInfo.from_json(error) if error else None,
            verified=data.get("verified"),
            written=data.get("written"),
            mapping_id=data.get("mapping_id"),
        )


@dataclass(frozen=True)
class ProcessingWarning:
    """Something the user should know about a document; ``message`` is English and
    holds no document text."""

    code: str
    message: str
    count: int | None = None
    pages: tuple[int, ...] | None = None
    block_id: str | None = None
    # Export is refused while it stands, unless allowed (content that cannot be
    # inspected: embedded objects, macros).
    blocking: bool = False

    @classmethod
    def from_json(cls, data: JSON) -> ProcessingWarning:
        return cls(
            code=data["code"],
            message=data.get("message", ""),
            count=data.get("count"),
            pages=_optional_tuple(data.get("pages")),
            block_id=data.get("block_id"),
            blocking=bool(data.get("blocking", False)),
        )


@dataclass(frozen=True)
class DocumentInfo:
    id: str
    name: str = _field(repr=False)  # the file name, which may hold a person's name
    status: str  # analyzing, ready, exporting, failed
    format: str | None = None
    size: int | None = None
    entity_types: tuple[str, ...] = ()
    found: Mapping[str, int] = _field(default_factory=dict)
    pending: int = 0
    suggestions: int = 0
    warnings: tuple[ProcessingWarning, ...] = ()
    has_report: bool = False

    @classmethod
    def from_json(cls, data: JSON) -> DocumentInfo:
        return cls(
            id=data["id"],
            name=data.get("name", ""),
            status=data["status"],
            format=data.get("format"),
            size=data.get("size"),
            entity_types=_tuple(data.get("entity_types")),
            found=dict(data.get("found") or {}),
            pending=data.get("pending", 0),
            suggestions=data.get("suggestions", 0),
            warnings=tuple(ProcessingWarning.from_json(w) for w in data.get("warnings") or ()),
            has_report=bool(data.get("has_report", False)),
        )


@dataclass(frozen=True)
class Location:
    """Where a detection is in the source file; only the fields that apply are set."""

    block_id: str
    line: int | None = None
    column: int | None = None
    page: int | None = None
    part: str | None = None
    sheet: str | None = _field(default=None, repr=False)  # sheet names can be sensitive
    cell: str | None = None
    row: int | None = None
    paragraph: int | None = None
    field: str | None = None

    @classmethod
    def from_json(cls, data: JSON) -> Location:
        return cls(
            block_id=data["block_id"],
            line=data.get("line"),
            column=data.get("column"),
            page=data.get("page"),
            part=data.get("part"),
            sheet=data.get("sheet"),
            cell=data.get("cell"),
            row=data.get("row"),
            paragraph=data.get("paragraph"),
            field=data.get("field"),
        )


@dataclass(frozen=True)
class Entity:
    """A detection. ``original_text`` is the sensitive value itself: keep it in memory,
    never log it."""

    id: str
    entity_type: str
    original_text: str = _field(repr=False)
    block_id: str
    start: int  # in the block, in code points
    end: int  # exclusive
    score: float
    language: str
    location: Location
    detection_method: str
    recognizer: str
    suggested_replacement: str = ""
    status: str = Review.PENDING.value
    replacement_override: str | None = None
    # Overlaps a detection of another type: review both.
    conflict: bool = False
    # Found only by a language model, with no rule behind it: kept unless approved.
    suggestion: bool = False
    # The full value when this is one piece of it and the rest is in the next block or the
    # one before (a name on two lines of a title page). Sensitive too.
    whole_text: str | None = _field(default=None, repr=False)

    @property
    def replacement(self) -> str:
        """What the value is replaced with at export."""
        return self.replacement_override or self.suggested_replacement

    @classmethod
    def from_json(cls, data: JSON) -> Entity:
        return cls(
            id=data["id"],
            entity_type=data["entity_type"],
            original_text=data["original_text"],
            block_id=data["block_id"],
            start=data["start"],
            end=data["end"],
            score=data["score"],
            language=data["language"],
            location=Location.from_json(data["location"]),
            detection_method=data["detection_method"],
            recognizer=data.get("recognizer", ""),
            suggested_replacement=data.get("suggested_replacement", ""),
            status=data.get("status", Review.PENDING.value),
            replacement_override=data.get("replacement_override"),
            conflict=bool(data.get("conflict", False)),
            suggestion=bool(data.get("suggestion", False)),
            whole_text=data.get("whole_text"),
        )


@dataclass(frozen=True)
class BlockOrigin:
    page: int | None = None
    about_page: int | None = None  # of a DOCX, which has no exact ones
    part: str | None = None
    sheet: str | None = _field(default=None, repr=False)
    cell: str | None = None
    row: int | None = None
    column: int | None = None
    row_span: int | None = None  # of a merged cell
    column_span: int | None = None
    table: str | None = None
    paragraph: int | None = None
    field: str | None = None

    @classmethod
    def from_json(cls, data: JSON) -> BlockOrigin:
        return cls(
            page=data.get("page"),
            about_page=data.get("about_page"),
            part=data.get("part"),
            sheet=data.get("sheet"),
            cell=data.get("cell"),
            row=data.get("row"),
            column=data.get("column"),
            row_span=data.get("row_span"),
            column_span=data.get("column_span"),
            table=data.get("table"),
            paragraph=data.get("paragraph"),
            field=data.get("field"),
        )


@dataclass(frozen=True)
class Block:
    """A piece of the document's text (a paragraph, a cell, a comment, ...)."""

    id: str
    kind: str
    text: str = _field(repr=False)
    origin: BlockOrigin = _field(default_factory=BlockOrigin)

    @classmethod
    def from_json(cls, data: JSON) -> Block:
        return cls(
            id=data["id"],
            kind=data["kind"],
            text=data["text"],
            origin=BlockOrigin.from_json(data.get("origin") or {}),
        )


@dataclass(frozen=True)
class PageSize:
    """A page as shown: points for a PDF, pixels for an image."""

    width: float
    height: float

    @classmethod
    def from_json(cls, data: JSON) -> PageSize:
        return cls(width=data["width"], height=data["height"])


@dataclass(frozen=True)
class Place:
    """One line of a value on a page: shares (0 to 1) of the page as shown, from its top
    left corner."""

    page: int
    x: float
    y: float
    width: float
    height: float

    @classmethod
    def from_json(cls, data: JSON) -> Place:
        return cls(data["page"], data["x"], data["y"], data["width"], data["height"])


@dataclass(frozen=True)
class TextSpan:
    """Characters ``start:end`` of a block's text."""

    start: int
    end: int
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False


@dataclass(frozen=True)
class BlockFormat:
    heading: int | None = None  # 1 to 9
    align: str | None = None  # left, center, right, justify
    indent: float = 0  # points, from the left
    # The number or bullet of a list item: it is not in the text.
    label: str | None = _field(default=None, repr=False)
    shaded: bool = False  # a cell with a colour behind it
    spans: tuple[TextSpan, ...] = ()

    @classmethod
    def from_json(cls, data: JSON) -> BlockFormat:
        return cls(
            heading=data.get("heading"),
            align=data.get("align"),
            indent=data.get("indent", 0),
            label=data.get("label"),
            shaded=data.get("shaded", False),
            spans=tuple(
                TextSpan(
                    start=s["start"],
                    end=s["end"],
                    bold=s.get("bold", False),
                    italic=s.get("italic", False),
                    underline=s.get("underline", False),
                    strike=s.get("strike", False),
                )
                for s in data.get("spans", ())
            ),
        )


@dataclass(frozen=True)
class TextPicture:
    """A picture in the text of a DOCX."""

    origin: BlockOrigin = _field(default_factory=BlockOrigin)
    before: str | None = None  # the block it stands before; None: after the last one
    part: str | None = None  # blocks read from it with OCR have it as ``origin.part``
    width: float | None = None  # points
    align: str | None = None
    ratio: float | None = None  # height to width
    shown: bool = True  # False: a format that cannot be shown

    @classmethod
    def from_json(cls, data: JSON) -> TextPicture:
        return cls(
            origin=BlockOrigin.from_json(data.get("origin") or {}),
            before=data.get("before"),
            part=data.get("part"),
            width=data.get("width"),
            align=data.get("align"),
            ratio=data.get("ratio"),
            shown=data.get("shown", True),
        )


@dataclass(frozen=True)
class Formatting:
    """How the text looks: by block id, only the blocks that do not look as usual."""

    blocks: dict[str, BlockFormat] = _field(default_factory=dict)
    pictures: tuple[TextPicture, ...] = ()

    @classmethod
    def from_json(cls, data: JSON) -> Formatting:
        return cls(
            blocks={k: BlockFormat.from_json(v) for k, v in data.get("blocks", {}).items()},
            pictures=tuple(TextPicture.from_json(p) for p in data.get("pictures", ())),
        )


@dataclass(frozen=True)
class PageArea:
    """An area to paint over (a signature, a stamp): whatever is under it is removed.
    ``page=None``: the same place on every page. Shares of the page, as in
    :class:`Place`."""

    page: int | None
    x: float
    y: float
    width: float
    height: float
    id: str = _field(default_factory=lambda: str(uuid4()))

    @classmethod
    def from_json(cls, data: JSON) -> PageArea:
        return cls(
            page=data.get("page"),
            x=data["x"],
            y=data["y"],
            width=data["width"],
            height=data["height"],
            id=data["id"],
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "page": self.page,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class Decision:
    """A reviewer's decision on one detection. ``scope=EVERYWHERE`` applies it to every
    pending occurrence of the same value."""

    entity_id: str
    status: Review
    replacement: str | None = _field(default=None, repr=False)
    scope: Scope = Scope.EVERYWHERE

    def to_json(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "entity_id": self.entity_id,
            "status": Review(self.status).value,
            "scope": Scope(self.scope).value,
        }
        if self.replacement is not None:
            body["replacement"] = self.replacement
        return body


@dataclass(frozen=True)
class Report:
    """A document's processing report: counts and checksums, never values.

    The parts most clients need are typed; ``data`` is the whole report as the engine
    sent it (``inspected``, ``found`` and ``verification`` in detail).
    """

    schema_version: int
    engine_version: str
    format: str
    source_sha256: str
    source_size: int
    mode: str
    pending_policy: str
    human_review: str  # none, partial, complete
    output_sha256: str | None = None  # set only when the output passed verification
    output_size: int | None = None
    allow_unsupported: bool = False
    refused: str | None = None  # why nothing was exported, if refused before verifying
    inspected: Mapping[str, Any] = _field(default_factory=dict)
    found: Mapping[str, Any] = _field(default_factory=dict)
    replaced_by_type: Mapping[str, int] = _field(default_factory=dict)
    approved: int = 0
    pending_redacted: int = 0
    suggestions_kept: int = 0
    rejected: int = 0
    areas: int = 0  # areas of pages painted over by hand
    warnings: tuple[Mapping[str, Any], ...] = ()
    verification: Mapping[str, Any] | None = None
    # The engine's reminder that automatic detection is never complete.
    statement: str = ""
    data: Mapping[str, Any] = _field(default_factory=dict, repr=False)

    @property
    def verified(self) -> bool:
        """The output passed verification. Automatic detection is never complete: a
        verified output still needs a person's look before it is shared."""
        return bool(self.verification and self.verification.get("passed") is True)

    @classmethod
    def from_json(cls, data: JSON) -> Report:
        return cls(
            schema_version=data["schema_version"],
            engine_version=data["engine_version"],
            format=data["format"],
            source_sha256=data["source_sha256"],
            source_size=data["source_size"],
            mode=data["mode"],
            pending_policy=data["pending_policy"],
            human_review=data["human_review"],
            output_sha256=data.get("output_sha256"),
            output_size=data.get("output_size"),
            allow_unsupported=bool(data.get("allow_unsupported", False)),
            refused=data.get("refused"),
            inspected=dict(data.get("inspected") or {}),
            found=dict(data.get("found") or {}),
            replaced_by_type=dict(data.get("replaced_by_type") or {}),
            approved=data.get("approved", 0),
            pending_redacted=data.get("pending_redacted", 0),
            suggestions_kept=data.get("suggestions_kept", 0),
            rejected=data.get("rejected", 0),
            areas=data.get("areas", 0),
            warnings=tuple(dict(w) for w in data.get("warnings") or ()),
            verification=dict(data["verification"]) if data.get("verification") else None,
            statement=data.get("statement", ""),
            data=dict(data),
        )


@dataclass(frozen=True)
class ExportResult:
    """A finished export: written only when verified."""

    document_id: str
    verified: bool
    written: bool
    # The saved mapping, when one was asked for (placeholders only).
    mapping_id: str | None
    report: Report


@dataclass(frozen=True)
class SavedMapping:
    """A saved mapping: which original each placeholder stands for, encrypted on this
    computer. ``name`` is empty when it cannot be read (its key is gone)."""

    id: str
    name: str = _field(repr=False)
    created: datetime
    expires: datetime
    readable: bool
    placeholders: int

    @classmethod
    def from_json(cls, data: JSON) -> SavedMapping:
        return cls(
            id=data["id"],
            name=data.get("name", ""),
            created=_datetime(data["created"]),
            expires=_datetime(data["expires"]),
            readable=bool(data["readable"]),
            placeholders=data.get("placeholders", 0),
        )


@dataclass(frozen=True)
class Restored:
    """An answer with the originals put back. ``unknown``: placeholders the mapping does
    not have; ``several_forms``: originals that had more than one written form."""

    text: str = _field(repr=False)
    restored: int
    unknown: tuple[str, ...] = ()
    several_forms: int = 0

    @classmethod
    def from_json(cls, data: JSON) -> Restored:
        return cls(
            text=data["text"],
            restored=data.get("restored", 0),
            unknown=_tuple(data.get("unknown")),
            several_forms=data.get("several_forms", 0),
        )


def _datetime(value: str) -> datetime:
    # Python 3.10's fromisoformat does not take "Z".
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
