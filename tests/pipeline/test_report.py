"""Per-document report: no values in it, warnings grouped, review state."""

import ast
import re
from pathlib import Path

import pytest

from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import AnalysisResult, ProcessingWarning, ReviewStatus
from engine.core.document_ir.models import DocumentFormat
from engine.core.pipeline.documents import (
    UnsupportedContentError,
    export_document,
    load_document,
)
from engine.core.pipeline.report import (
    WARNING_KINDS,
    DocumentReport,
    HumanReview,
    WarningKind,
    build_document_report,
    warning_kind,
)
from engine.core.pipeline.review import add_manual_entity
from engine.evaluation.corpus import load_corpus
from engine.evaluation.document_corpus import build_cases
from engine.parsers.base import SourceFile

ENGINE = Path(__file__).parents[2] / "engine"
CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"


def report_for(
    source: SourceFile, analysis: AnalysisResult | None = None, analyzer: Analyzer | None = None
) -> DocumentReport:
    loaded = load_document(source)
    if analysis is None:
        assert analyzer is not None
        analysis = analyzer.analyze(loaded.document)
    mode, policy = AnonymizationMode.PLACEHOLDER, PendingPolicy.REDACT
    try:
        outcome = export_document(loaded, analysis, mode, policy)
    except UnsupportedContentError as error:
        return build_document_report(
            loaded.document, len(source.data), analysis, mode, policy,
            refused=str(error), parse_warnings=loaded.warnings,
        )  # fmt: skip
    passed = outcome.report.verification.passed
    return build_document_report(
        loaded.document, len(source.data), analysis, mode, policy,
        export=outcome.report, output=outcome.data if passed else None,
        parse_warnings=loaded.warnings,
    )  # fmt: skip


def empty_analysis(source: SourceFile) -> tuple[object, AnalysisResult]:
    document = load_document(source).document
    return document, AnalysisResult(
        document_id=document.id,
        format=document.format,
        source_sha256=document.source_sha256,
        engine_version="test",
        entity_types=["PERSON", "KZ_IIN"],
    )


def test_every_warning_code_has_a_kind() -> None:
    codes: set[str] = set()
    for path in ENGINE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        codes.update(re.findall(r'code="([a-z0-9_]+)"', text))
        for suffix in ("thumbnail_removed", "values_removed"):
            if f'code=f"{{prefix}}_{suffix}"' in text:
                codes.update({f"docx_{suffix}", f"xlsx_{suffix}"})
    assert len(codes) > 30
    assert sorted(codes - set(WARNING_KINDS)) == []
    assert sorted(set(WARNING_KINDS) - codes) == []  # no stale entries


# Messages whose interpolated parts are words, not numbers a client should show.
_WORDED = {
    "kk_ner_unavailable",
    "ru_ner_fallback",
    "csv_encoding_changed",
    "{prefix}_thumbnail_removed",
}


def test_warnings_with_numbers_give_them_apart() -> None:
    """A client words a warning in its own language from the code, ``count`` and
    ``pages``: every message that interpolates a number must also give it there."""
    missing: list[str] = []
    for path in ENGINE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in ast.walk(tree):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "ProcessingWarning"
            ):
                continue
            keywords = {k.arg: k.value for k in call.keywords}
            message, code = keywords.get("message"), keywords.get("code")
            if not isinstance(message, ast.JoinedStr) or code is None:
                continue
            name = ast.unparse(code).strip("f'\"")
            if name in _WORDED:
                continue
            if "count" not in keywords and "pages" not in keywords:
                missing.append(f"{path.name}:{call.lineno} {name}")
    assert missing == []


def test_report_keeps_counts_and_pages() -> None:
    from tests.documents.pdf_builder import build_pdf

    source = SourceFile("a.pdf", build_pdf(scanned_page=True))
    _, analysis = empty_analysis(source)
    report = report_for(source, analysis)
    (scanned,) = [w for w in report.warnings if w.code == "pdf_scanned_pages"]
    assert scanned.pages
    assert "pages" in DocumentReport.model_validate_json(report.model_dump_json()).warnings[
        report.warnings.index(scanned)
    ].model_dump(exclude_none=True)


def test_the_desktop_application_words_every_warning() -> None:
    """The window shows warnings in Russian from their codes: none may be missing."""
    source = (ENGINE.parent / "apps" / "desktop" / "src" / "warnings.ts").read_text("utf-8")
    table = source[source.index("export const WARNINGS") :]
    worded = set(re.findall(r"^  ([a-z0-9_]+): ", table, flags=re.MULTILINE))
    assert sorted(set(WARNING_KINDS) - worded) == []
    assert sorted(worded - set(WARNING_KINDS)) == []


def test_blocking_and_unknown_warnings() -> None:
    assert warning_kind(ProcessingWarning(code="new", message="m")) is WarningKind.ATTENTION
    blocking = ProcessingWarning(code="docx_comments", message="m", blocking=True)
    assert warning_kind(blocking) is WarningKind.NOT_INSPECTED


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ((), HumanReview.NONE),
        ((ReviewStatus.PENDING, ReviewStatus.PENDING), HumanReview.NONE),
        ((ReviewStatus.APPROVED, ReviewStatus.PENDING), HumanReview.PARTIAL),
        ((ReviewStatus.APPROVED, ReviewStatus.REJECTED), HumanReview.COMPLETE),
    ],
)
def test_human_review(statuses: tuple[ReviewStatus, ...], expected: HumanReview) -> None:
    source = SourceFile("a.txt", "Ким Алексей и Ким Алексей, ИИН 900101300126.".encode())
    document, analysis = empty_analysis(source)
    if statuses:
        add_manual_entity(document, analysis, "Ким Алексей", "PERSON")  # type: ignore[arg-type]
    for entity, status in zip(analysis.entities, statuses, strict=True):
        entity.status = status
    report = report_for(source, analysis)
    assert report.human_review is expected
    assert report.found.detections == len(statuses)


def test_report_of_a_refused_export() -> None:
    from tests.documents.pdf_builder import build_pdf

    source = SourceFile("a.pdf", build_pdf(javascript=True))
    _, analysis = empty_analysis(source)
    report = report_for(source, analysis)
    assert report.refused is not None
    assert report.verification is None
    assert report.output_sha256 is None
    codes = [w.code for w in report.warnings_of(WarningKind.NOT_INSPECTED)]
    assert "pdf_javascript" in codes
    assert report.inspected.pages == 2
    assert report.format is DocumentFormat.PDF


@pytest.mark.models
@pytest.mark.parametrize(
    "case", build_cases(load_corpus(CORPUS.glob("*.yaml"))), ids=lambda c: c.id
)
def test_report_holds_no_values(case: object, analyzer: Analyzer) -> None:
    from engine.evaluation.document_corpus import DocumentCase

    assert isinstance(case, DocumentCase)
    report = report_for(SourceFile(case.name, case.data), analyzer=analyzer)
    assert report.verification is not None
    assert report.verification.passed
    assert report.output_sha256 is not None
    # A year of birth ("1985") turns up by chance in a hash or a size, which change with
    # PyMuPDF's timestamps: numbers are matched as whole numbers, outside the hashes.
    hashes = {"source_sha256", "output_sha256"}
    assert all(re.fullmatch(r"[0-9a-f]{64}", getattr(report, name)) for name in hashes)
    text = report.model_dump_json(exclude=hashes)
    for gold in case.gold:
        if gold.text.isdigit():
            assert re.search(rf"(?<!\d){gold.text}(?!\d)", text) is None, gold.text
        else:
            assert gold.text not in text, gold.text
    assert case.name not in text
    assert "corpus-" not in text
    for sheet in ("Заметки", "Архив", "Реестр", "Notes", "Archive", "Register", "Тізілім"):
        assert sheet not in text
    assert report.found.detections >= len({g.text for g in case.gold}) // 2
    assert sum(report.replaced_by_type.values()) > 0
