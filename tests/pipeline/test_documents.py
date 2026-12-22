"""The document pipeline's safety net, independent of any one format."""

from dataclasses import replace

import pytest

from engine.config import EngineSettings
from engine.core.anonymization.anonymizer import ReplacementPlan
from engine.core.detection.analyzer import Analyzer
from engine.core.document_ir.models import DocumentIR
from engine.core.pipeline.documents import LoadedDocument, export_document, load_document
from engine.exporters.base import ExportResult
from engine.parsers.base import DocumentError, ParseResult, SourceFile
from engine.parsers.text import TextParser

TEXT = "Клиент: ИИН 900101300126.\r\n\r\nПочта a.kim@gmail.com, тел. 8 701 123 45 67."


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


def loaded(text: str = TEXT, name: str = "a.txt") -> LoadedDocument:
    return load_document(SourceFile(name, text.encode("utf-8")))


def test_text_export_replaces_and_verifies(deterministic: Analyzer) -> None:
    document = loaded()
    outcome = export_document(document, deterministic.analyze(document.document))
    output = outcome.data.decode("utf-8")
    assert output == (
        "Клиент: ИИН [KZ_IIN_001].\r\n\r\nПочта [EMAIL_ADDRESS_001], тел. [PHONE_NUMBER_001]."
    )
    assert outcome.report.verification.passed
    assert outcome.report.verification.readable


class LeakyExporter:
    """Forgets to replace the e-mail address: verification must catch it."""

    def export(
        self, source: SourceFile, document: DocumentIR, plan: ReplacementPlan
    ) -> ExportResult:
        kept = [r for r in plan.replacements if r.entity_type != "EMAIL_ADDRESS"]
        partial = replace(plan, replacements=tuple(kept))
        from engine.core.anonymization.anonymizer import apply_to_text

        return ExportResult(apply_to_text(document, partial).encode("utf-8"))


def test_verification_catches_an_exporter_that_leaks(deterministic: Analyzer) -> None:
    document = loaded()
    leaky = replace(document, handler=replace(document.handler, exporter=LeakyExporter()))
    outcome = export_document(leaky, deterministic.analyze(document.document))
    verification = outcome.report.verification
    assert not verification.passed
    assert verification.residual_by_type == {"EMAIL_ADDRESS": 1}


class UnreadableOutputParser(TextParser):
    """Parses the original, but cannot read the exported file back."""

    def surfaces(self, source: SourceFile) -> list[str]:
        raise DocumentError("cannot read")

    def parse(self, source: SourceFile) -> ParseResult:
        return super().parse(source)


def test_output_that_cannot_be_read_back_fails_verification(deterministic: Analyzer) -> None:
    document = loaded()
    broken = replace(document, handler=replace(document.handler, parser=UnreadableOutputParser()))
    outcome = export_document(broken, deterministic.analyze(document.document))
    assert not outcome.report.verification.passed
    assert not outcome.report.verification.readable


def test_analysis_of_another_file_is_refused(deterministic: Analyzer) -> None:
    analysis = deterministic.analyze(loaded().document)
    with pytest.raises(ValueError, match="different file"):
        export_document(loaded(TEXT + " "), analysis)


def test_output_of_a_cp1251_file_is_utf8(deterministic: Analyzer) -> None:
    document = load_document(SourceFile("a.txt", TEXT.encode("cp1251")))
    assert [w.code for w in document.warnings] == ["encoding_cp1251"]
    outcome = export_document(document, deterministic.analyze(document.document))
    assert "[KZ_IIN_001]" in outcome.data.decode("utf-8")
