from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.config import EngineSettings
from engine.core.anonymization.anonymizer import BLACKOUT_TEXT, anonymize
from engine.core.anonymization.models import (
    AnonymizationMode,
    PendingPolicy,
    PendingReviewError,
)
from engine.core.detection.analyzer import Analyzer
from engine.core.detection.models import AnalysisResult, ReviewStatus
from engine.core.document_ir.models import DocumentIR
from engine.core.document_ir.text_builder import build_text_document
from engine.core.pipeline.review import (
    add_manual_entity,
    occurrences,
    set_status,
    set_status_everywhere,
    set_status_where,
)


@pytest.fixture(scope="module")
def deterministic() -> Analyzer:
    """No NER models: only deterministic recognizers and initials-style names."""
    return Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)


TEXT = (
    "Клиент: ИИН 900101300126, тел. 8 701 123 45 67.\r\n\r\n"
    "Повторно: +7 (701) 123-45-67, почта a.kim@gmail.com, ИИН 900101300126.\n"
    "Сервер 10.0.0.5 указан в акте."
)


def analyze(analyzer: Analyzer, text: str = TEXT) -> tuple[DocumentIR, AnalysisResult]:
    document = build_text_document(text)
    return document, analyzer.analyze(document)


def test_placeholders_replace_values_consistently(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    result = anonymize(document, analysis)
    assert result.text == (
        "Клиент: ИИН [KZ_IIN_001], тел. [PHONE_NUMBER_001].\r\n\r\n"
        "Повторно: [PHONE_NUMBER_001], почта [EMAIL_ADDRESS_001], ИИН [KZ_IIN_001].\n"
        "Сервер [IP_ADDRESS_001] указан в акте."
    )
    report = result.report
    assert report.verification.passed
    assert report.pending_redacted == len(analysis.entities)
    assert report.replaced_by_type == {
        "KZ_IIN": 2,
        "PHONE_NUMBER": 2,
        "EMAIL_ADDRESS": 1,
        "IP_ADDRESS": 1,
    }


def test_blackout_has_fixed_width(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    text = anonymize(document, analysis, mode=AnonymizationMode.BLACKOUT).text
    assert text.count(BLACKOUT_TEXT) == 6
    assert "900101300126" not in text
    assert "[" not in text


def test_rejected_values_stay_and_are_counted(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    set_status_where(analysis, ReviewStatus.REJECTED, entity_type="IP_ADDRESS")
    result = anonymize(document, analysis)
    assert "10.0.0.5" in result.text
    assert result.report.rejected == 1
    assert result.report.verification.passed  # rejected on purpose, not a leak


def test_pending_fail_policy(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    with pytest.raises(PendingReviewError) as info:
        anonymize(document, analysis, pending=PendingPolicy.FAIL)
    assert info.value.count == len(analysis.entities)
    set_status_where(analysis, ReviewStatus.APPROVED)
    assert anonymize(document, analysis, pending=PendingPolicy.FAIL).report.approved == 6


def test_replacement_override(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    email = next(e for e in analysis.entities if e.entity_type == "EMAIL_ADDRESS")
    set_status(analysis, email.id, ReviewStatus.APPROVED, replacement="[КОНТАКТ]")
    assert "почта [КОНТАКТ]," in anonymize(document, analysis).text


def test_one_decision_for_every_occurrence(deterministic: Analyzer) -> None:
    text = "IP 10.0.0.1, снова 10.0.0.1 и\n10.0.0.1; другой 10.0.0.2."
    document = build_text_document(text)
    analysis = deterministic.analyze(document)
    first = analysis.entities[0]
    assert len(occurrences(analysis, first.id)) == 3
    assert set_status_everywhere(analysis, first.id, ReviewStatus.REJECTED) == 3
    statuses = [e.status for e in analysis.entities]
    assert statuses == [ReviewStatus.REJECTED] * 3 + [ReviewStatus.PENDING]
    # Already decided occurrences are left alone by a later decision.
    other = analysis.entities[3]
    assert set_status_everywhere(analysis, other.id, ReviewStatus.APPROVED) == 1
    assert "[IP_ADDRESS_002]" in anonymize(document, analysis).text


def test_decide_by_text(deterministic: Analyzer) -> None:
    document = build_text_document("IP 10.0.0.1 и 10.0.0.1, почта a.b@example.kz.")
    analysis = deterministic.analyze(document)
    assert set_status_where(analysis, ReviewStatus.REJECTED, text="10.0.0.1") == 2
    assert set_status_where(analysis, ReviewStatus.REJECTED, text="10.0.0.9") == 0
    assert [e.status for e in analysis.entities].count(ReviewStatus.PENDING) == 1


def test_manual_entity_is_added_everywhere_and_numbered_next(deterministic: Analyzer) -> None:
    text = "Ответственный: Ержан. ИИН 900101300126.\n\nЕржан подписал. Ержанов не причём."
    document, analysis = analyze(deterministic, text)
    assert add_manual_entity(document, analysis, "Ержан", "PERSON") == 2
    result = anonymize(document, analysis)
    assert result.text == (
        "Ответственный: [PERSON_001]. ИИН [KZ_IIN_001].\n\n"
        "[PERSON_001] подписал. Ержанов не причём."
    )
    assert result.report.verification.passed


def test_manual_entity_overrides_contained_detection(deterministic: Analyzer) -> None:
    text = "Счёт клиента KZ-900101300126-01 закрыт."
    document, analysis = analyze(deterministic, text)
    add_manual_entity(document, analysis, "KZ-900101300126-01", "ACCOUNT")
    types = [e.entity_type for e in analysis.entities]
    assert types == ["ACCOUNT"]
    assert anonymize(document, analysis).text == "Счёт клиента [ACCOUNT_001] закрыт."


def test_overlapping_spans_are_replaced_as_union(deterministic: Analyzer) -> None:
    text = "Код 900101300126 в системе."
    document, analysis = analyze(deterministic, text)
    (iin,) = analysis.entities
    partial = iin.model_copy(
        update={
            "id": uuid4(),
            "entity_type": "INTERNAL_CODE",
            "start": 0,
            "end": 8,
            "original_text": text[0:8],  # "Код 9001": ends inside the IIN
            "location": document.location("b1", 0),
            "suggested_replacement": "[INTERNAL_CODE_001]",
        }
    )
    analysis.entities.append(partial)
    result = anonymize(document, analysis)
    assert result.text == "[KZ_IIN_001] в системе."  # one replacement for the union


def test_stale_analysis_is_refused(deterministic: Analyzer) -> None:
    _, analysis = analyze(deterministic)
    with pytest.raises(ValueError, match="different file"):
        anonymize(build_text_document(TEXT + " "), analysis)


def test_verification_catches_a_missed_occurrence(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    # Simulate a detection that only covered one occurrence of the IIN.
    iins = [e for e in analysis.entities if e.entity_type == "KZ_IIN"]
    analysis.entities.remove(iins[1])
    report = anonymize(document, analysis).report.verification
    assert not report.passed
    assert report.residual_by_type == {"KZ_IIN": 1}
    assert report.unreviewed_by_type == {"KZ_IIN": 1}


def test_verification_catches_differently_formatted_phone(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    phones = [e for e in analysis.entities if e.entity_type == "PHONE_NUMBER"]
    analysis.entities.remove(phones[1])  # "+7 (701) 123-45-67" left in place
    report = anonymize(document, analysis).report.verification
    assert report.residual_by_type == {"PHONE_NUMBER": 1}


def test_report_never_contains_values(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic)
    result = anonymize(document, analysis)
    dumped = result.report.model_dump_json() + repr(result)
    for value in ("900101300126", "a.kim@gmail.com", "10.0.0.5", "701 123"):
        assert value not in dumped


@settings(max_examples=40, deadline=None)
@given(
    prefix=st.text(alphabet="абв где ABC.,\n", max_size=30),
    suffix=st.text(alphabet="абв где ABC.,\n", max_size=30),
)
def test_text_outside_spans_is_unchanged(deterministic: Analyzer, prefix: str, suffix: str) -> None:
    text = f"{prefix} ИИН 900101300126 {suffix}"
    document, analysis = analyze(deterministic, text)
    result = anonymize(document, analysis)
    assert result.text == text.replace("900101300126", "[KZ_IIN_001]")


BANK_TEXT = (
    "Плательщик: ИИК KZ89 998K ZT00 0001 2345, карта 4276 3901 4528 3317, "
    "БИН 170540005616, БИК PRMRKZKA.\n"
    "Повторно: KZ89998KZT0000012345, 4276-3901-4528-3317, 170540005616."
)


def test_bank_details_are_replaced_and_bic_is_not_looked_for(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, BANK_TEXT)
    assert "BIC" not in analysis.entity_types
    result = anonymize(document, analysis)
    assert result.report.verification.passed
    assert result.text.count("[KZ_IBAN_001]") == 2  # one value, written two ways
    assert result.text.count("[PAYMENT_CARD_001]") == 2
    assert result.text.count("[KZ_BIN_001]") == 2
    assert "PRMRKZKA" in result.text


@pytest.mark.parametrize("entity_type", ["KZ_IBAN", "PAYMENT_CARD"])
def test_verification_catches_bank_values_written_differently(
    deterministic: Analyzer, entity_type: str
) -> None:
    document, analysis = analyze(deterministic, BANK_TEXT)
    second = [e for e in analysis.entities if e.entity_type == entity_type][1]
    analysis.entities.remove(second)  # the second spelling stays in the output
    report = anonymize(document, analysis).report
    assert report.verification.residual_by_type == {entity_type: 1}
    assert report.verification.unreviewed_by_type == {entity_type: 1}


def test_verification_catches_an_iban_respaced_beyond_the_recognizer(
    deterministic: Analyzer,
) -> None:
    from engine.core.detection.models import DetectedEntity
    from engine.core.verification.residual import verify_output

    _, analysis = analyze(deterministic, "ИИК KZ89998KZT0000012345")
    (iban,) = analysis.entities
    assert isinstance(iban, DetectedEntity)
    # Gaps of four spaces: the recognizer does not read it as one value, the residual
    # check (all whitespace removed) does; so does a hyphenated copy.
    for copy in ("KZ89    998K    ZT00    0001    2345", "KZ89-998K-ZT00-0001-2345"):
        output = f"ИИК [KZ_IBAN_001], копия: {copy}"
        assert verify_output(output, [iban], [], []).residual_by_type == {"KZ_IBAN": 1}
