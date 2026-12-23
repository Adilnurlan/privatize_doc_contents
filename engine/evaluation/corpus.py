"""Benchmark the analyzer on an annotated corpus (see ``tests/fixtures/corpus/README.md``).

Metrics, per language and entity type (CLAUDE.md §13):

* **exact** precision / recall / F1: predicted span equals the gold span, same type;
* **overlap** precision / recall: spans of the same type intersect (name boundaries are
  fuzzy: "Dr. Anna Schmidt" vs "Anna Schmidt");
* **coverage**: share of gold characters covered by any detection of any type, i.e. what
  would actually be removed (redaction completeness).

Samples in the corpus are synthetic; scores describe this corpus only.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import regex
import yaml

from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.text_builder import build_text_document

__all__ = ["BenchmarkResult", "Sample", "Span", "evaluate", "format_table", "load_corpus"]

Span = tuple[int, int, str]  # absolute start, end, entity type


@dataclass(frozen=True)
class Sample:
    id: str
    lang: str
    kind: str
    text: str
    gold: tuple[Span, ...]
    # (start, end, person number) of each name whose person is known (generated samples):
    # the names of one person should share a placeholder.
    people: tuple[tuple[int, int, int], ...] = ()


def load_corpus(paths: Iterable[Path]) -> list[Sample]:
    samples: list[Sample] = []
    for path in sorted(paths):
        for raw in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
            text: str = raw["text"]
            gold: set[Span] = set()
            for item in raw.get("entities") or []:
                value = item["text"]
                pattern = regex.compile(rf"(?<!\w){regex.escape(value)}(?!\w)")
                matches = [m.span() for m in pattern.finditer(text)]
                if not matches:
                    raise ValueError(f"{raw['id']}: gold text not found: {value!r}")
                gold.update((s, e, item["type"]) for s, e in matches)
            # "James" also matches inside "James O'Connor": keep the longest span only.
            gold = {
                g
                for g in gold
                if not any(o != g and o[2] == g[2] and o[0] <= g[0] and g[1] <= o[1] for o in gold)
            }
            samples.append(
                Sample(raw["id"], raw["lang"], raw.get("kind", ""), text, tuple(sorted(gold)))
            )
    return samples


@dataclass
class Counts:
    tp_exact: int = 0
    tp_overlap_pred: int = 0  # predictions overlapping some gold of the same type
    tp_overlap_gold: int = 0  # gold overlapped by some prediction of the same type
    predicted: int = 0
    gold: int = 0
    gold_chars: int = 0
    covered_chars: int = 0

    def add(self, other: Counts) -> None:
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    @property
    def precision(self) -> float:
        return self.tp_exact / self.predicted if self.predicted else 1.0

    @property
    def recall(self) -> float:
        return self.tp_exact / self.gold if self.gold else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def overlap_precision(self) -> float:
        return self.tp_overlap_pred / self.predicted if self.predicted else 1.0

    @property
    def overlap_recall(self) -> float:
        return self.tp_overlap_gold / self.gold if self.gold else 1.0

    @property
    def coverage(self) -> float:
        return self.covered_chars / self.gold_chars if self.gold_chars else 1.0


@dataclass
class BenchmarkResult:
    by_group: dict[tuple[str, str], Counts] = field(default_factory=lambda: defaultdict(Counts))
    # (sample id, kind of error, entity type, value) - for local debugging only.
    errors: list[tuple[str, str, str, str]] = field(default_factory=list)

    def total(self, lang: str | None = None, entity_type: str | None = None) -> Counts:
        result = Counts()
        for (group_lang, group_type), counts in self.by_group.items():
            if lang not in (None, group_lang) or entity_type not in (None, group_type):
                continue
            result.add(counts)
        return result


def _overlaps(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def evaluate(analyzer: Analyzer, samples: Sequence[Sample]) -> BenchmarkResult:
    result = BenchmarkResult()
    for sample in samples:
        document = build_text_document(sample.text)
        analysis = analyzer.analyze(document)
        predicted: set[Span] = set()
        for entity in analysis.entities:
            if entity.suggestion:
                continue  # model-only suggestion: kept, not replaced, unless approved
            offset = document.block(entity.block_id).offset or 0  # text: always set
            predicted.add((offset + entity.start, offset + entity.end, entity.entity_type))

        types = {t for _, _, t in predicted} | {t for _, _, t in sample.gold}
        for entity_type in types:
            gold = [g for g in sample.gold if g[2] == entity_type]
            pred = [p for p in predicted if p[2] == entity_type]
            counts = result.by_group[(sample.lang, entity_type)]
            counts.gold += len(gold)
            counts.predicted += len(pred)
            counts.tp_exact += len(set(gold) & set(pred))
            counts.tp_overlap_pred += sum(any(_overlaps(p, g) for g in gold) for p in pred)
            counts.tp_overlap_gold += sum(any(_overlaps(g, p) for p in pred) for g in gold)
            for start, end, _ in gold:
                counts.gold_chars += end - start
                counts.covered_chars += sum(
                    any(p[0] <= i < p[1] for p in predicted) for i in range(start, end)
                )
            for span in set(gold) - set(pred):
                result.errors.append(
                    (sample.id, "missed", entity_type, sample.text[span[0] : span[1]])
                )
            for span in set(pred) - set(gold):
                result.errors.append(
                    (sample.id, "extra", entity_type, sample.text[span[0] : span[1]])
                )
    return result


def format_table(result: BenchmarkResult) -> str:
    langs = sorted({lang for lang, _ in result.by_group})
    types = sorted({t for _, t in result.by_group})
    header = (
        f"{'lang':6} {'type':14} {'gold':>5} {'pred':>5} {'P':>7} {'R':>7} {'F1':>7} "
        f"{'P~':>7} {'R~':>7} {'cover':>7}"
    )
    lines = [header, "-" * len(header)]

    def row(lang: str, entity_type: str, c: Counts) -> str:
        return (
            f"{lang:6} {entity_type:14} {c.gold:5} {c.predicted:5} {c.precision:7.1%} "
            f"{c.recall:7.1%} {c.f1:7.1%} {c.overlap_precision:7.1%} "
            f"{c.overlap_recall:7.1%} {c.coverage:7.1%}"
        )

    for lang in langs:
        for entity_type in types:
            if (lang, entity_type) in result.by_group:
                lines.append(row(lang, entity_type, result.by_group[(lang, entity_type)]))
    lines.append("-" * len(header))
    for entity_type in types:
        lines.append(row("all", entity_type, result.total(entity_type=entity_type)))
    lines.append(row("all", "ALL", result.total()))
    lines.append(
        "P/R/F1: exact span match.  P~/R~: overlapping span of the same type.  "
        "cover: share of gold characters removed by any detection."
    )
    return "\n".join(lines)
