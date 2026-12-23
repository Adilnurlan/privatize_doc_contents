"""Do the names of one person share a placeholder, and only theirs? (Phase 4, step 3.)

Generated samples know whose each name is (``Sample.people``). The sample is analysed and
given placeholders as the anonymizer gives them; every name of a person that a
``PERSON`` detection covers takes that detection's placeholder.

* **split**: a person whose found names got more than one placeholder ("Иванов Иван" →
  ``[PERSON_001]``, "Иванову И." → ``[PERSON_002]``): the reader of the output sees two
  people;
* **merge**: a placeholder given to names of more than one person (husband and wife
  "Есенов" and "Есенова" both ``[PERSON_001]``): the reader sees one person. A merge is
  the worse error: it changes what the document says.

Names not found are counted apart (recall is :mod:`engine.evaluation.corpus`'s).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from engine.core.anonymization.placeholders import assign_placeholders
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.entity_types import PERSON
from engine.core.document_ir.text_builder import build_text_document
from engine.evaluation.corpus import Sample

__all__ = ["ConsistencyCounts", "evaluate_consistency", "format_consistency"]


@dataclass
class ConsistencyCounts:
    people: int = 0  # people with at least two names found
    split: int = 0  # of them, with more than one placeholder
    placeholders: int = 0  # placeholders given to names of known people
    merged: int = 0  # of them, shared by more than one person
    names: int = 0
    found: int = 0
    # (sample id, error, the names involved): local debugging of generated samples only.
    errors: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)


def evaluate_consistency(
    analyzer: Analyzer, samples: Sequence[Sample]
) -> dict[str, ConsistencyCounts]:
    """Counts per language, and ``"all"``."""
    result: dict[str, ConsistencyCounts] = defaultdict(ConsistencyCounts)
    for sample in samples:
        if not sample.people:
            continue
        document = build_text_document(sample.text)
        entities = [
            e
            for e in analyzer.analyze(document).entities
            if e.entity_type == PERSON and not e.suggestion
        ]
        assign_placeholders(entities, document)
        spans = []
        for entity in entities:
            offset = document.block(entity.block_id).offset or 0
            spans.append((offset + entity.start, offset + entity.end, entity.suggested_replacement))

        by_person: dict[int, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        by_placeholder: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
        for counts in (result[sample.lang], result["all"]):
            counts.names += len(sample.people)
        for start, end, person in sample.people:
            # The detection that covers most of the name.
            best = max(
                ((min(end, e) - max(start, s), p) for s, e, p in spans if s < end and start < e),
                default=None,
            )
            if best is None or best[1] is None:
                continue
            name = sample.text[start:end]
            by_person[person][best[1]].append(name)
            by_placeholder[best[1]][person].append(name)
            for counts in (result[sample.lang], result["all"]):
                counts.found += 1

        for found in by_person.values():
            if sum(len(names) for names in found.values()) < 2:
                continue
            split = len(found) > 1
            for counts in (result[sample.lang], result["all"]):
                counts.people += 1
                counts.split += split
            if split:
                names = tuple(n for group in found.values() for n in group)
                result["all"].errors.append((sample.id, "split", names))
        for owners in by_placeholder.values():
            merged = len(owners) > 1
            for counts in (result[sample.lang], result["all"]):
                counts.placeholders += 1
                counts.merged += merged
            if merged:
                names = tuple(n for group in owners.values() for n in group)
                result["all"].errors.append((sample.id, "merge", names))
    return dict(result)


def format_consistency(result: dict[str, ConsistencyCounts]) -> str:
    header = (
        f"{'lang':7} {'names':>6} {'found':>6} {'people':>7} {'split':>7} "
        f"{'placeh.':>8} {'merged':>7}"
    )
    lines = [header, "-" * len(header)]
    for lang in sorted(result, key=lambda k: (k == "all", k)):
        c = result[lang]
        split = c.split / c.people if c.people else 0.0
        merged = c.merged / c.placeholders if c.placeholders else 0.0
        lines.append(
            f"{lang:7} {c.names:6} {c.found:6} {c.people:7} {split:7.1%} "
            f"{c.placeholders:8} {merged:7.1%}"
        )
    lines.append(
        "people: people with two or more names found; split: share of them with more than "
        "one placeholder.  merged: share of placeholders given to more than one person."
    )
    return "\n".join(lines)
