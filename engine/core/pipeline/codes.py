"""QR codes of PDF pages and image files: found, shown, painted over, checked (ADR 0033).

A code is data a person cannot read by eye: a link with an account number, a payment, a
contact. The library that reads codes is C++ and gets pictures nobody checked, so it runs
only in a child process (:mod:`engine.code_worker`), limited in time and memory as the
probe is. A crash there leaves the document as it is, with a warning that blocks the
export: pages were not looked at.

Then a code is a block of the document (:func:`with_codes`), and its place on the page is
known, so the review shows it as any found value. On export nothing is written into a
code: the place is painted over (:func:`paint_codes`) as an area a person painted
(ADR 0028), and checked as one. Besides, the codes of the output are read again
(:func:`check_codes`).
"""

from __future__ import annotations

import json
import subprocess
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import unquote

from engine.core.anonymization.models import VerificationReport
from engine.core.anonymization.plan import ReplacementPlan
from engine.core.detection.entity_types import QR_CODE
from engine.core.detection.models import DetectedEntity, ProcessingWarning
from engine.core.document_ir.layout import PageArea, PageLayout
from engine.core.document_ir.models import (
    CODE_KINDS,
    BlockKind,
    BlockOrigin,
    DocumentFormat,
    DocumentIR,
    TextBlock,
)
from engine.core.pipeline.probe import DEFAULT_MEMORY_MB, start_reader, watched
from engine.core.verification.residual import verify_output
from engine.parsers.base import SourceFile

__all__ = [
    "CODE_FORMATS",
    "Code",
    "CodeReading",
    "check_codes",
    "code_surface",
    "codes_warning",
    "not_codes",
    "paint_codes",
    "read_codes",
    "with_codes",
    "without_codes",
]

CODE_FORMATS = frozenset({DocumentFormat.PDF, DocumentFormat.IMAGE})
PAGE_SECONDS = 30.0
# The whole document: so much, and a second more for each page.
DOCUMENT_SECONDS = 60.0
_MAX_LINE = 20_000_000
_MARGIN = 0.04  # of the code's larger side, painted around it

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Code:
    page: int
    box: Box  # shares of the page as shown
    text: str | None = field(repr=False)  # None: it could not be read


@dataclass(frozen=True)
class CodeReading:
    codes: tuple[Code, ...] = ()
    # Pages that were not looked at, or only in part.
    missed: tuple[int, ...] = ()


# --- reading -------------------------------------------------------------------------


def read_codes(
    source: SourceFile,
    document_format: DocumentFormat,
    pages: int,
    *,
    seconds: float = PAGE_SECONDS,
    memory_mb: int = DEFAULT_MEMORY_MB,
) -> CodeReading:
    """The QR codes of the ``pages`` pages of a document. Never raises: a page that could
    not be read is in ``missed``."""
    everything = tuple(range(1, pages + 1))
    try:
        child = start_reader("engine.code_worker", document_format.value)
    except OSError:
        return CodeReading(missed=everything)
    codes: list[Code] = []
    seen: set[int] = set()
    deadline = time.monotonic() + DOCUMENT_SECONDS + pages
    try:
        with (
            suppress(OSError, ValueError, KeyError, TypeError),
            watched(child, seconds, memory_mb * 2**20) as more_time,
        ):
            _send(child, source.data)
            while time.monotonic() < deadline and (answer := _answer(child)) is not None:
                page = answer["page"]
                codes.extend(_code(page, pages, *code) for code in answer["codes"])
                if answer["whole"] is True:
                    seen.add(page)
                more_time()
    finally:
        child.kill()
        child.wait()
        for stream in (child.stdin, child.stdout):
            if stream is not None:
                with suppress(OSError):  # what was left to write goes nowhere
                    stream.close()
    return CodeReading(tuple(codes), tuple(p for p in everything if p not in seen))


def _code(page: Any, pages: int, text: Any, *box: Any) -> Code:
    """What the child says, believed only as far as it makes sense."""
    if not (isinstance(page, int) and 1 <= page <= pages) or not isinstance(text, str | None):
        raise TypeError("not a code")
    x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in box)
    if not (x0 < x1 and y0 < y1):
        raise ValueError("not a place on the page")
    return Code(page, (x0, y0, x1, y1), text)


def _send(child: subprocess.Popen[bytes], data: bytes) -> None:
    if child.stdin is None:  # pragma: no cover (it is a pipe)
        raise OSError("no pipe")
    child.stdin.write(len(data).to_bytes(8, "big"))
    child.stdin.write(data)
    child.stdin.flush()


def _answer(child: subprocess.Popen[bytes]) -> dict[str, Any] | None:
    """A page's codes; None after the last page."""
    if child.stdout is None:  # pragma: no cover (it is a pipe)
        raise OSError("no pipe")
    line = child.stdout.readline(_MAX_LINE)
    if not line.endswith(b"\n"):
        raise OSError("the child ended")
    answer: dict[str, Any] = json.loads(line)
    return None if "done" in answer else answer


def codes_warning(reading: CodeReading) -> list[ProcessingWarning]:
    if not reading.missed:
        return []
    shown = ", ".join(str(p) for p in reading.missed[:10])
    return [
        ProcessingWarning(
            code="codes_not_read",
            pages=reading.missed,
            count=len(reading.missed),
            message=f"QR codes on page(s) {shown} were not looked for: reading them went past "
            "a limit or stopped. A code there would stay. Export is refused unless "
            "unsupported content is explicitly allowed.",
            blocking=True,
        )
    ]


# --- codes as blocks -----------------------------------------------------------------


def with_codes(
    document: DocumentIR, layout: PageLayout | None, codes: Sequence[Code]
) -> tuple[DocumentIR, dict[str, Code]]:
    """The document with a block for each code, after the text of its page, and the codes
    by block. Their places are added to ``layout``."""
    if not codes:
        return document, {}
    by_page: dict[int, list[tuple[str, TextBlock]]] = {}
    found: dict[str, Code] = {}
    unread = 0
    image = document.format is DocumentFormat.IMAGE
    for code in codes:
        here = by_page.setdefault(code.page, [])
        number = len(here) + 1
        block_id = f"image#code{number}" if image else f"p{code.page}#code{number}"
        text, kind = code.text, BlockKind.CODE
        if text is None:
            unread += 1  # numbered, so that each is decided by itself
            text, kind = f"QR {unread}", BlockKind.UNREAD_CODE
        origin = BlockOrigin() if image else BlockOrigin(page=code.page)
        here.append((block_id, TextBlock(id=block_id, kind=kind, text=text, origin=origin)))
        found[block_id] = code
        if layout is not None:
            layout.add(block_id, code.page, [(code.box, 1)] * len(text))

    last: dict[int, int] = {}  # the place of the last block of a page
    for index, block in enumerate(document.blocks):
        if block.origin.page is not None:
            last[block.origin.page] = index
    after: dict[int, list[TextBlock]] = {}
    for page in sorted(by_page):
        # After the page's text, or that of the nearest page before with any.
        before = [index for p, index in last.items() if p <= page]
        place = max(before, default=len(document.blocks) - 1 if image else -1)
        after.setdefault(place, []).extend(block for _, block in by_page[page])
    blocks = list(after.get(-1, []))
    for index, block in enumerate(document.blocks):
        blocks.append(block)
        blocks.extend(after.get(index, []))
    return _with_blocks(document, blocks), found


def without_codes(document: DocumentIR) -> DocumentIR:
    """The document as its parser read it, and as its exporter expects it."""
    blocks = [b for b in document.blocks if b.kind not in CODE_KINDS]
    return document if len(blocks) == len(document.blocks) else _with_blocks(document, blocks)


def _with_blocks(document: DocumentIR, blocks: Sequence[TextBlock]) -> DocumentIR:
    # Made anew, not copied: a copy would keep the index of the blocks it had.
    fields = {name: getattr(document, name) for name in DocumentIR.model_fields}
    return DocumentIR(**{**fields, "blocks": tuple(blocks)})


# --- painting ------------------------------------------------------------------------


def paint_codes(plan: ReplacementPlan, codes: Mapping[str, Code]) -> ReplacementPlan:
    """The plan with every code that has something to replace painted over whole."""
    painted = [b for b in dict.fromkeys(r.block_id for r in plan.replacements) if b in codes]
    if not painted:
        return plan
    return replace(
        plan,
        replacements=tuple(r for r in plan.replacements if r.block_id not in codes),
        areas=(*plan.areas, *(_area(codes[block_id]) for block_id in painted)),
        codes=tuple(painted),
    )


def _area(code: Code) -> PageArea:
    x0, y0, x1, y1 = code.box
    # The page's sides differ, and so do the shares a margin takes of them.
    x0, x1 = max(x0 - _MARGIN * (x1 - x0), 0.0), min(x1 + _MARGIN * (x1 - x0), 1.0)
    y0, y1 = max(y0 - _MARGIN * (y1 - y0), 0.0), min(y1 + _MARGIN * (y1 - y0), 1.0)
    return PageArea(page=code.page, x=x0, y=y0, width=x1 - x0, height=y1 - y0)


# --- the check -----------------------------------------------------------------------


def check_codes(
    verification: VerificationReport,
    output: CodeReading,
    plan: ReplacementPlan,
    source: CodeReading,
    codes: Mapping[str, Code],
    entity_types: Sequence[str],
) -> VerificationReport:
    """The verification with the codes read back from the output.

    A painted code must not be there. One the reviewer kept may be, unless it holds a value
    that was replaced elsewhere. One nobody saw was never reviewed. Something that looks
    like a code and cannot be read is no news: what was painted is checked as an area."""
    missed = set(source.missed)
    if set(output.missed) - missed:
        return verification.model_copy(update={"passed": False, "readable": False})
    painted = set(plan.codes)
    kept = Counter((c.page, c.text) for b, c in codes.items() if b not in painted)
    gone = {c.text for b, c in codes.items() if b in painted}
    residual = Counter(verification.residual_by_type)
    unreviewed = Counter(verification.unreviewed_by_type)
    texts: set[str] = set()
    for code in output.codes:
        if code.text is None:
            continue
        if kept[code.page, code.text] > 0:
            kept[code.page, code.text] -= 1
            texts.add(code.text)
        elif code.text in gone:
            residual[QR_CODE] += 1
        elif code.page not in missed and QR_CODE in entity_types:
            unreviewed[QR_CODE] += 1
    values = not_codes(plan.replaced, codes)
    if QR_CODE in entity_types:  # otherwise they were checked with the document's text
        residual[QR_CODE] += sum(
            not verify_output(
                code_surface(text), values, not_codes(plan.rejected, codes), ()
            ).passed
            for text in texts
        )
    by_reviewer = {e.original_text for e in plan.rejected if e.entity_type == QR_CODE}
    return verification.model_copy(
        update={
            "passed": verification.passed and not +residual and not +unreviewed,
            "residual_by_type": dict(+residual),
            "unreviewed_by_type": dict(+unreviewed),
            "kept_by_reviewer": verification.kept_by_reviewer + len(by_reviewer & texts),
        }
    )


def code_surface(text: str) -> str:
    """What a code says, and what the link in it means."""
    meant = unquote(text)
    return text if meant == text else f"{text}\n\n{meant}"


def not_codes(
    entities: Iterable[DetectedEntity], codes: Mapping[str, Code]
) -> tuple[DetectedEntity, ...]:
    return tuple(e for e in entities if e.entity_type != QR_CODE or e.block_id not in codes)
