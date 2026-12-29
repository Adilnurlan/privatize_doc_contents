"""What an export replaces and removes, as the exporters get it.

Apart from :mod:`engine.core.anonymization.anonymizer`, which makes plans, so that the
exporters can be used without the detection engine: the process that draws pages for the
review imports them (:mod:`engine.render_worker`) and must start quickly.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.models import DetectedEntity
from engine.core.document_ir.layout import PageArea

__all__ = ["Replacement", "ReplacementPlan"]


@dataclass(frozen=True, slots=True)
class Replacement:
    """Replace ``[start, end)`` of a block with ``text``. Holds no original value."""

    block_id: str
    start: int
    end: int
    text: str
    entity_type: str


@dataclass(frozen=True)
class ReplacementPlan:
    mode: AnonymizationMode
    pending_policy: PendingPolicy
    # Sorted by block order then start; never overlapping inside a block.
    replacements: tuple[Replacement, ...]
    # The entities behind the plan, for verification. They hold original values.
    replaced: tuple[DetectedEntity, ...] = field(repr=False)
    rejected: tuple[DetectedEntity, ...] = field(repr=False)
    approved: int = 0
    pending_redacted: int = 0
    # Pending suggestions, kept: what a model found that nobody approved.
    suggestions_kept: int = 0
    # Every date, month and year of the source document: a date of birth the fresh scan
    # finds among them was seen by the analysis (see verify_output). Values, kept in memory.
    known_dates: frozenset[str] = field(default=frozenset(), repr=False)
    # The changed blocks with the plan applied, a replaced date of birth as a redaction
    # mark: what the date-of-birth scan reads again (see verify_output).
    rescans: tuple[str, ...] = field(default=(), repr=False)
    # Areas of pages painted over: everything under them is removed. Those of a person come
    # first, then those of QR codes.
    areas: tuple[PageArea, ...] = ()
    # The same in the pictures of a DOCX or XLSX, by image part; a picture is one page.
    pictures: Mapping[str, tuple[PageArea, ...]] = field(default_factory=dict)
    # The blocks of QR codes that are painted over (engine.core.pipeline.codes).
    codes: tuple[str, ...] = ()
    # The output has lines, and one may break inside a value (see verify_output).
    lines: bool = False
    # The replaced values that the source document also has with other spaces or a line
    # break between their words, or over two blocks (see verify_output).
    respaced: frozenset[str] = field(default=frozenset(), repr=False)

    @property
    def by_hand(self) -> int:
        """How many areas a person painted."""
        return len(self.areas) + sum(map(len, self.pictures.values())) - len(self.codes)

    def by_block(self) -> dict[str, list[Replacement]]:
        grouped: dict[str, list[Replacement]] = {}
        for replacement in self.replacements:
            grouped.setdefault(replacement.block_id, []).append(replacement)
        return grouped
