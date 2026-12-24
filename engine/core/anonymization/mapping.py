"""The reversible mapping of an export, and putting the originals back into a text.

A mapping is what an export replaced: each placeholder (``[PERSON_001]``) with the
original text it stands for. It exists only in placeholder mode: a blackout cannot be
reversed. The originals are taken from the document at the replaced spans, so a
mapping holds exactly what the output no longer does.

The main use: the user sends the anonymized document to an AI service, gets an answer
that speaks of ``[PERSON_001]``, and has the originals put back (:func:`restore`).
Mappings are kept only in the encrypted store (:mod:`engine.storage.mappings`), never
with an exported document.

One placeholder can stand for several forms of a value ("Иванов", "Иванову": one
person). The answer's grammar is unknown, so the first form in the document is put back,
and the result says how many placeholders had more than one form.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import regex

from engine.core.anonymization.anonymizer import ReplacementPlan
from engine.core.anonymization.models import AnonymizationMode
from engine.core.document_ir.models import DocumentIR

__all__ = ["MappingEntry", "RestoreResult", "mapping_entries", "restore"]

# A placeholder of the engine's form, as in placeholders.placeholder().
_PLACEHOLDER = regex.compile(r"\[[A-Z][A-Z0-9_]*_\d{3,}\]")
# What an answer may hold that looks like a placeholder of any form.
_PLACEHOLDER_LIKE = regex.compile(r"\[[A-Z][A-Z0-9_]*_\d+\]")


@dataclass(frozen=True, slots=True)
class MappingEntry:
    """A placeholder, its type and the originals it replaced, in document order."""

    placeholder: str
    entity_type: str
    originals: tuple[str, ...]

    def __repr__(self) -> str:  # never the originals
        return f"MappingEntry({self.placeholder!r}, {self.entity_type!r}, {len(self.originals)})"


def mapping_entries(document: DocumentIR, plan: ReplacementPlan) -> tuple[MappingEntry, ...]:
    """What the plan replaced, by placeholder. Empty for a blackout. A replacement the
    user typed in review ("Клиент") is not a placeholder and is left out: putting the
    original back for every "Клиент" in an answer would be a guess."""
    if plan.mode is not AnonymizationMode.PLACEHOLDER:
        return ()
    texts = {block.id: block.text for block in document.blocks}
    found: dict[str, tuple[str, list[str]]] = {}
    for replacement in plan.replacements:
        if not _PLACEHOLDER.fullmatch(replacement.text):
            continue
        original = texts[replacement.block_id][replacement.start : replacement.end]
        _, originals = found.setdefault(replacement.text, (replacement.entity_type, []))
        if original not in originals:
            originals.append(original)
    return tuple(
        MappingEntry(placeholder, entity_type, tuple(originals))
        for placeholder, (entity_type, originals) in found.items()
    )


@dataclass(frozen=True, slots=True)
class RestoreResult:
    text: str
    restored: int  # placeholders put back
    unknown: tuple[str, ...]  # placeholder-like tokens the mapping does not have
    several_forms: int  # placeholders put back whose value had more than one form

    def __repr__(self) -> str:  # never the text
        return f"RestoreResult(restored={self.restored}, unknown={len(self.unknown)})"


def restore(text: str, entries: Sequence[MappingEntry]) -> RestoreResult:
    """The text with every placeholder of the mapping replaced by its first original."""
    originals = {entry.placeholder: entry.originals for entry in entries if entry.originals}
    restored = 0
    used: set[str] = set()

    def put_back(match: regex.Match[str]) -> str:
        nonlocal restored
        token = match.group()
        forms = originals.get(token)
        if forms is None:
            return token
        restored += 1
        used.add(token)
        return forms[0]

    result = _PLACEHOLDER_LIKE.sub(put_back, text)
    unknown = sorted({m.group() for m in _PLACEHOLDER_LIKE.finditer(text)} - set(originals))
    several = sum(len(originals[token]) > 1 for token in used)
    return RestoreResult(result, restored, tuple(unknown), several)
