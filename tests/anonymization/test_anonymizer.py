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
from engine.core.verification.residual import verify_output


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


def test_manual_entity_is_found_across_a_line_break(deterministic: Analyzer) -> None:
    # A paragraph of a PDF keeps its line ends: a name may break at one.
    text = "Журнал ведёт Сауле Тестова.\nПодпись: Сауле\nТестова. Сверено: Сауле  Тестова."
    document, analysis = analyze(deterministic, text)
    assert add_manual_entity(document, analysis, "Сауле Тестова", "PERSON") == 3
    result = anonymize(document, analysis)
    assert result.text == (
        "Журнал ведёт [PERSON_001].\nПодпись: [PERSON_001]. Сверено: [PERSON_001]."
    )
    assert result.report.verification.passed


def test_other_text_leaves_the_detections_inside_it(deterministic: Analyzer) -> None:
    clause = "Скидка 15 % действует для ИИН 900101300126 до конца года."
    document, analysis = analyze(deterministic, f"Пункт 1.\n\n{clause}\n\nПункт 2.")
    assert add_manual_entity(document, analysis, clause, "OTHER") == 1
    result = anonymize(document, analysis)
    assert result.text == "Пункт 1.\n\n[OTHER_001]\n\nПункт 2."
    assert result.report.verification.passed
    # Kept after all: the identifier inside is still hidden.
    other = next(e for e in analysis.entities if e.entity_type == "OTHER")
    set_status(analysis, other.id, ReviewStatus.REJECTED)
    assert "для ИИН [KZ_IIN_001] до конца года" in anonymize(document, analysis).text
    # Nor does a value marked later lose it, or the text its decision.
    add_manual_entity(document, analysis, "Пункт", "OTHER")
    add_manual_entity(document, analysis, "Скидка", "ROLE")
    text = anonymize(document, analysis).text
    assert "[ROLE_001] 15 % действует для ИИН [KZ_IIN_001]" in text
    # Hiding a part of the kept text hides that part only.
    add_manual_entity(document, analysis, "конца года.", "OTHER")
    text = anonymize(document, analysis).text
    assert "15 % действует для ИИН [KZ_IIN_001] до [OTHER_" in text


def test_other_text_is_found_whatever_its_case_and_neighbours(deterministic: Analyzer) -> None:
    source = "СРОК ОПЛАТЫ: пять дней.Срок оплаты не продлевается. Сроки иные."
    document, analysis = analyze(deterministic, source)
    assert add_manual_entity(document, analysis, "Срок оплаты", "OTHER") == 2
    assert add_manual_entity(document, analysis, "пять дней.", "OTHER") == 1
    result = anonymize(document, analysis)
    assert result.text == "[OTHER_001]: [OTHER_002][OTHER_001] не продлевается. Сроки иные."
    assert result.report.verification.passed


@pytest.mark.parametrize("kind", ["OTHER", "ORGANIZATION"])
def test_a_word_broken_after_a_hyphen_is_marked_too(deterministic: Analyzer, kind: str) -> None:
    source = "Сервис Ромашка-Тест.\nОплату получает Ромашка-\nТест, а ключи Ромаш-\nка-Тест."
    document, analysis = analyze(deterministic, source)
    assert add_manual_entity(document, analysis, "Ромашка-Тест", kind) == 3
    result = anonymize(document, analysis)
    name = f"[{kind}_001]"
    assert result.text == f"Сервис {name}.\nОплату получает {name}, а ключи {name}."
    assert result.report.verification.passed
    # One that is left is noticed.
    analysis.entities = [e for e in analysis.entities if "\n" not in e.original_text]
    assert anonymize(document, analysis).report.verification.residual_by_type == {kind: 1}


def test_marking_a_value_leaves_earlier_decisions_alone(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, "Проект Альфа и проект Бета.")
    add_manual_entity(document, analysis, "Альфа", "OTHER")
    set_status(analysis, analysis.entities[0].id, ReviewStatus.REJECTED)
    add_manual_entity(document, analysis, "Бета", "OTHER")
    assert anonymize(document, analysis).text == "Проект Альфа и проект [OTHER_002]."
    # Marked again, it is hidden again.
    add_manual_entity(document, analysis, "Альфа", "OTHER")
    assert anonymize(document, analysis).text == "Проект [OTHER_001] и проект [OTHER_002]."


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
    # No letters of a legal form: "A AB" is a company.
    prefix=st.text(alphabet="абв где QXZ.,\n", max_size=30),
    suffix=st.text(alphabet="абв где QXZ.,\n", max_size=30),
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


DOB_TEXT = (
    "Анкета. Дата рождения: 12.08.1992.\n"
    "Повторно: 12 августа 1992 г.; отец 1960 г.р.; договор от 01.09.2015.\n"
    "Ким Виталий, 07.02.1983, ИИН 830207350400."
)


def test_dates_of_birth_are_replaced_and_other_dates_kept(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, DOB_TEXT)
    result = anonymize(document, analysis)
    assert result.report.verification.passed
    assert result.text == (
        "Анкета. Дата рождения: [DATE_OF_BIRTH_001].\n"
        "Повторно: [DATE_OF_BIRTH_001] г.; отец [DATE_OF_BIRTH_002] г.р.; "
        "договор от 01.09.2015.\n"
        "Ким Виталий, [DATE_OF_BIRTH_003], ИИН [KZ_IIN_001]."
    )
    (warning,) = [w for w in analysis.warnings if w.code == "dates_without_birth_label"]
    assert warning.message.startswith("1 date(s)")
    assert warning.count == 1


def test_verification_catches_a_date_of_birth_written_another_way(
    deterministic: Analyzer,
) -> None:
    document, analysis = analyze(deterministic, DOB_TEXT)
    copy = next(e for e in analysis.entities if e.original_text == "12 августа 1992")
    analysis.entities.remove(copy)
    report = anonymize(document, analysis).report
    assert report.verification.residual_by_type == {"DATE_OF_BIRTH": 1}


def test_a_birth_year_elsewhere_is_not_a_residual(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import default_scanners, verify_output

    _, analysis = analyze(deterministic, "Отец 1960 г.р.")
    (year,) = analysis.entities
    scanners = default_scanners(["DATE_OF_BIRTH"])
    ok = verify_output(
        "Отец [DATE_OF_BIRTH_001] г.р., дом построен в 1960 году.", [year], [], scanners
    )
    assert ok.passed
    # The same year with its label is found again by the fresh scan.
    left = verify_output("Отец [DATE_OF_BIRTH_001] г.р., мать 1960 г.р.", [year], [], scanners)
    assert left.unreviewed_by_type == {"DATE_OF_BIRTH": 1}


def test_dates_of_birth_can_be_left_out(deterministic: Analyzer) -> None:
    settings = deterministic.settings.model_copy(
        update={"entities": deterministic.settings.entities - {"DATE_OF_BIRTH"}}
    )
    analyzer = Analyzer(settings, kazakh_ner_factory=None)
    document, analysis = analyze(analyzer, DOB_TEXT)
    assert {e.entity_type for e in analysis.entities} == {"KZ_IIN"}
    assert "dates_without_birth_label" not in {w.code for w in analysis.warnings}
    assert "12.08.1992" in anonymize(document, analysis).text


def test_blackout_does_not_lend_a_birth_label_to_the_next_date(deterministic: Analyzer) -> None:
    # Placeholders stop a label with their digits; a blackout bar must too, or the fresh
    # scan reads "Дата рождения: █████; 01.09.2015" as an unreviewed date of birth.
    text = (
        "Дата рождения: 13.03.1998; 01.09.2015 принят.\nРодился 13.03.1998 в г. Алматы, 01.09.2015."
    )
    document, analysis = analyze(deterministic, text)
    result = anonymize(document, analysis, mode=AnonymizationMode.BLACKOUT)
    assert result.report.verification.passed
    assert result.text.count("01.09.2015") == 2


def test_a_replacement_without_digits_does_not_lend_a_label(deterministic: Analyzer) -> None:
    # "Дата рождения: [скрыто], выдан 01.02.2015": the fresh scan would read the next
    # date as labelled, but the analysis saw that date in the source.
    document, analysis = analyze(deterministic, "Дата рождения: 13.03.1998, выдан 01.02.2015.")
    (dob,) = analysis.entities
    set_status(analysis, dob.id, ReviewStatus.APPROVED, replacement="[скрыто]")
    result = anonymize(document, analysis)
    assert result.text == "Дата рождения: [скрыто], выдан 01.02.2015."
    assert result.report.verification.passed


def test_the_fresh_scan_still_finds_a_labelled_date_the_source_did_not_have() -> None:
    from engine.core.verification.residual import default_scanners, verify_output

    scanners = default_scanners(["DATE_OF_BIRTH"])
    output = "Дата рождения: 13.03.1998"
    assert verify_output(output, [], [], scanners).unreviewed_by_type == {"DATE_OF_BIRTH": 1}
    seen = verify_output(output, [], [], scanners, known_dates=frozenset({"1998-03-13"}))
    assert seen.passed


def test_document_dates_holds_every_reading_month_and_year() -> None:
    from engine.core.verification.residual import document_dates

    assert document_dates(["05/06/1979; март 1998", "в 2015 году"]) == {
        "1979-06-05",
        "1979-05-06",
        "1998-03",
        "1979",
        "1998",
        "2015",
    }


def test_verification_reads_a_date_in_a_spreadsheet_formula(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import verify_output

    _, analysis = analyze(deterministic, "Дата рождения: 13.03.1998")
    (dob,) = analysis.entities
    report = verify_output("<f>DATE(1998,3,13)</f><v>[DATE_OF_BIRTH_001]</v>", [dob], [], [])
    assert report.residual_by_type == {"DATE_OF_BIRTH": 1}
    assert verify_output("<f>DATE(1998,3,14)</f>", [dob], [], []).passed


def test_verification_compares_either_reading_of_a_date(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import verify_output

    _, analysis = analyze(deterministic, "Date of birth: 5 June 1979")
    (dob,) = analysis.entities
    assert verify_output("Copy: 05/06/1979", [dob], [], []).residual_by_type == {"DATE_OF_BIRTH": 1}


def test_a_birth_month_elsewhere_is_not_a_residual(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import verify_output

    _, analysis = analyze(deterministic, "Дата рождения: март 1998")
    (month,) = analysis.entities
    assert month.original_text == "март 1998"
    assert verify_output("Отчёт за март 1998 года", [month], [], []).passed


def test_one_decision_covers_every_spelling_of_a_date(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, DOB_TEXT)
    first = next(e for e in analysis.entities if e.original_text == "12.08.1992")
    assert {e.original_text for e in occurrences(analysis, first.id)} == {
        "12.08.1992",
        "12 августа 1992",
    }
    assert set_status_everywhere(analysis, first.id, ReviewStatus.REJECTED) == 2
    text = anonymize(document, analysis).text
    assert "12.08.1992" in text
    assert "12 августа 1992" in text

    _, analysis = analyze(deterministic, DOB_TEXT)
    assert set_status_where(analysis, ReviewStatus.REJECTED, text="1992-08-12") == 2


def test_a_manual_date_of_birth_marks_every_spelling(deterministic: Analyzer) -> None:
    document = build_text_document("Ким В.: 1998-03-13.\n\nСправка: 13 марта 1998; 14.03.1998.")
    analysis = deterministic.analyze(document)
    assert add_manual_entity(document, analysis, "13.03.1998", "DATE_OF_BIRTH") == 2
    manual = sorted(e.original_text for e in analysis.entities if e.recognizer == "manual")
    assert manual == ["13 марта 1998", "1998-03-13"]
    assert anonymize(document, analysis).report.verification.passed


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("Date of birth: 03/04/2015\nInvoice date: 4 March 2015", 1),
        ("Дата рождения: 05.06.1979\nПриказ № 7 от 06/05/1979", 1),
        # "03.04.2015" says which reading is meant: 4 March is another date.
        ("DOB: 03.04.2015\nDate of birth: 03/04/2015\nInvoice date: 4 March 2015", 2),
    ],
)
def test_an_ambiguous_date_linked_to_a_kept_date_is_one_value(
    deterministic: Analyzer, text: str, values: int
) -> None:
    document, analysis = analyze(deterministic, text)
    births = [e for e in analysis.entities if e.entity_type == "DATE_OF_BIRTH"]
    # Linked by its only matching reading, the other date is the same value.
    assert len({e.suggested_replacement for e in births}) == values
    # The reviewer keeps the other document's date; the date of birth is replaced.
    kept = max(births, key=lambda e: e.start)  # the other document's date, last
    for entity in births:
        status = ReviewStatus.REJECTED if entity is kept else ReviewStatus.APPROVED
        set_status(analysis, entity.id, status)
    result = anonymize(document, analysis)
    assert kept.original_text in result.text
    assert result.report.verification.passed
    assert result.report.verification.kept_by_reviewer == 1


def test_an_ambiguous_date_of_birth_still_finds_its_other_spelling(
    deterministic: Analyzer,
) -> None:
    from engine.core.verification.residual import verify_output

    _, analysis = analyze(deterministic, "Date of birth: 03/04/2015")
    (dob,) = analysis.entities
    # Not kept by the reviewer: a copy read either way is a residual.
    for copy in ("4 March 2015", "3 April 2015"):
        assert verify_output(copy, [dob], [], []).residual_by_type == {"DATE_OF_BIRTH": 1}


def test_two_extensions_of_one_line_are_two_values(deterministic: Analyzer) -> None:
    text = "Бухгалтерия: +7 727 250 00 00 доб. 100\nКадры: +7 727 250 00 00 доб. 345"
    document, analysis = analyze(deterministic, text)
    phones = [e for e in analysis.entities if e.entity_type == "PHONE_NUMBER"]
    assert len({e.suggested_replacement for e in phones}) == 2
    set_status(analysis, phones[1].id, ReviewStatus.REJECTED)
    assert set_status_everywhere(analysis, phones[0].id, ReviewStatus.APPROVED) == 1
    result = anonymize(document, analysis)
    assert "доб. 345" in result.text
    assert "доб. 100" not in result.text
    assert result.report.verification.passed


def test_a_reviewers_replacement_next_to_a_date_is_checked_again(
    deterministic: Analyzer,
) -> None:
    # "[ФИО]" brings the birth label next to a date the analysis did not mark.
    document, analysis = analyze(
        deterministic, "Дата рождения Сапаровой Айгерим Болатовны: 13.03.1998"
    )
    assert add_manual_entity(document, analysis, "Сапаровой Айгерим Болатовны", "PERSON") == 1
    (person,) = (e for e in analysis.entities if e.entity_type == "PERSON")
    set_status(analysis, person.id, ReviewStatus.APPROVED, replacement="[ФИО]")
    result = anonymize(document, analysis)
    assert result.text == "Дата рождения [ФИО]: 13.03.1998"
    assert result.report.verification.unreviewed_by_type == {"DATE_OF_BIRTH": 1}


@pytest.mark.parametrize(
    "source", ["Сапаров А.Б., 1998 г.р., принят 01.02.2020.", "Дата рождения: март 1998."]
)
def test_a_year_or_month_of_birth_left_in_the_output_fails(
    deterministic: Analyzer, source: str
) -> None:
    from engine.core.anonymization.anonymizer import plan_replacements, verify_surfaces

    document, analysis = analyze(deterministic, source)
    plan = plan_replacements(document, analysis)
    assert plan.replacements
    # An exporter that changed nothing: the date of birth is still there.
    report = verify_surfaces([source], plan, analysis.entity_types)
    assert not report.passed
    assert "DATE_OF_BIRTH" in report.unreviewed_by_type


def test_a_kept_ambiguous_date_does_not_hide_a_copy_of_the_date_of_birth() -> None:
    from engine.core.verification.residual import verify_output

    document = build_text_document("Дата рождения: 04.03.2015. Анкета от 03/04/2015.")
    dob, form = (
        e.model_copy(update={"entity_type": "DATE_OF_BIRTH"})
        for e in Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
        .analyze(document)
        .entities
    )
    assert (dob.original_text, form.original_text) == ("04.03.2015", "03/04/2015")
    # "03/04/2015" (3 April here) is kept; it can be read as 4 March too, but the copy
    # "4 марта 2015" is the date of birth, not that kept date.
    output = "Дата рождения: [DATE_OF_BIRTH_001]. Анкета от 03/04/2015. Копия: 4 марта 2015"
    report = verify_output(output, [dob], [form], [])
    assert report.residual_by_type == {"DATE_OF_BIRTH": 1}
    output = "Дата рождения: [DATE_OF_BIRTH_001]. Анкета от 03/04/2015."
    assert verify_output(output, [dob], [form], []).passed


@pytest.mark.parametrize("main_line", ["+7 727 250 00 00", "8 (727) 250-00-00"])
def test_a_replaced_number_inside_a_kept_one_is_kept(
    deterministic: Analyzer, main_line: str
) -> None:
    # The kept extension number holds the main line, written either way.
    text = f"Приёмная: тел. {main_line}.\nИванов И.И.: тел. +7 727 250 00 00 доб. 100."
    document, analysis = analyze(deterministic, text)
    for entity in analysis.entities:
        rejected = "доб." in entity.original_text
        set_status(
            analysis, entity.id, ReviewStatus.REJECTED if rejected else ReviewStatus.APPROVED
        )
    result = anonymize(document, analysis)
    assert "+7 727 250 00 00 доб. 100" in result.text
    assert result.report.verification.passed
    assert result.report.verification.kept_by_reviewer == 1
    # A copy of the main line outside the kept one is still a residual.
    from engine.core.verification.residual import verify_output

    plan_phone = next(e for e in analysis.entities if e.original_text == main_line)
    kept = next(e for e in analysis.entities if "доб." in e.original_text)
    output = result.text + " Факс: 8 727 250 00 00."
    assert verify_output(output, [plan_phone], [kept], []).residual_by_type == {"PHONE_NUMBER": 1}


def test_two_peoples_dates_stay_two_values_beside_an_ambiguous_date(
    deterministic: Analyzer,
) -> None:
    text = (
        "Иванов И.И., дата рождения: 03.04.2015.\n"
        "Петров П.П., дата рождения: 04.03.2015.\n"
        "Договор от 03/04/2015."
    )
    _, analysis = analyze(deterministic, text)
    births = {
        e.original_text: e.suggested_replacement
        for e in analysis.entities
        if e.entity_type == "DATE_OF_BIRTH"
    }
    assert births["03.04.2015"] != births["04.03.2015"]


@pytest.mark.parametrize("guest", ["Ли Минжан", "Ли Ен"])
def test_a_name_inside_another_name_than_the_kept_one_is_a_residual(guest: str) -> None:
    from engine.core.detection.models import DetectedEntity, DetectionMethod
    from engine.core.document_ir.models import Language
    from engine.core.verification.residual import verify_output

    text = f"Ответственный: Ли. Докладчик: Ли Мин (министр). Гость: {guest}."
    document = build_text_document(text)
    block = document.blocks[0]

    def person(value: str, status: ReviewStatus) -> DetectedEntity:
        start = block.text.index(value)
        return DetectedEntity(
            entity_type="PERSON",
            original_text=value,
            block_id=block.id,
            start=start,
            end=start + len(value),
            score=0.9,
            language=Language.RU,
            location=document.location(block.id, start),
            detection_method=DetectionMethod.NER,
            recognizer="spacy",
            status=status,
            suggested_replacement="[PERSON_001]",
        )

    replaced = person("Ли", ReviewStatus.APPROVED)
    kept = person("Ли Мин", ReviewStatus.REJECTED)
    output = f"Ответственный: [PERSON_001]. Докладчик: Ли Мин (министр). Гость: {guest}."
    # "Ли" inside the kept "Ли Мин" is that kept name; in the guest's name it is not,
    # even where the guest's name starts with the kept one.
    assert verify_output(output, [replaced], [kept], []).residual_by_type == {"PERSON": 1}
    output = "Ответственный: [PERSON_001]. Докладчик: Ли Мин (министр)."
    assert verify_output(output, [replaced], [kept], []).passed


def test_one_address_written_two_ways_gets_one_placeholder(deterministic: Analyzer) -> None:
    text = (
        "Адрес: г. Алматы, ул. Абая, д. 10, кв. 5.\n"
        "Повторно: г. Алматы, улица Абая, 10, квартира 5. Соседи: г. Алматы, ул. Абая, д. 10, "
        "кв. 6. Филиал: г. Астана, ул. Абая, д. 10, кв. 5."
    )
    document, analysis = analyze(deterministic, text)
    result = anonymize(document, analysis)
    # One home written two ways; the neighbours' flat and the same in another city differ.
    assert result.text == (
        "Адрес: [ADDRESS_001].\nПовторно: [ADDRESS_001]. Соседи: [ADDRESS_002]. "
        "Филиал: [ADDRESS_003]."
    )
    assert result.report.verification.passed


# --- organizations --------------------------------------------------------------------


def with_suggestion(document: DocumentIR, analysis: AnalysisResult, value: str) -> AnalysisResult:
    """``analysis`` plus a model's suggestion of an organization at every ``value``."""
    from engine.core.anonymization.placeholders import assign_placeholders
    from engine.core.detection.models import DetectedEntity, DetectionMethod
    from engine.core.document_ir.models import Language

    for block in document.blocks:
        start = block.text.find(value)
        while start >= 0:
            analysis.entities.append(
                DetectedEntity(
                    entity_type="ORGANIZATION",
                    original_text=value,
                    block_id=block.id,
                    start=start,
                    end=start + len(value),
                    score=0.85,
                    language=Language.RU,
                    location=document.location(block.id, start),
                    detection_method=DetectionMethod.NER,
                    recognizer="spacy:test",
                    suggestion=True,
                )
            )
            start = block.text.find(value, start + 1)
    assign_placeholders(analysis.entities, document)
    return analysis


def test_organizations_share_a_placeholder_with_their_bare_name(deterministic: Analyzer) -> None:
    text = (
        "ТОО «Каспий Технолоджи» и «Каспий Технолоджи» ЖШС.\n"
        "Каспий Технолоджи оплатит. АО «Альфа» и Альфа; Казахстан."
    )
    document, analysis = analyze(deterministic, text)
    result = anonymize(document, analysis)
    assert result.text == (
        "[ORGANIZATION_001] и [ORGANIZATION_001].\n"
        "[ORGANIZATION_001] оплатит. [ORGANIZATION_002] и [ORGANIZATION_002]; Казахстан."
    )
    assert result.report.verification.passed


def test_one_decision_covers_every_spelling_of_an_organization(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, "ТОО «Альфа Плюс» и Альфа Плюс; АО «Бета».")
    first = analysis.entities[0]
    assert [e.original_text for e in occurrences(analysis, first.id)] == [
        "ТОО «Альфа Плюс»",
        "Альфа Плюс",
    ]
    set_status_everywhere(analysis, first.id, ReviewStatus.REJECTED)
    assert anonymize(document, analysis).text == (
        "ТОО «Альфа Плюс» и Альфа Плюс; [ORGANIZATION_002]."
    )


def test_pending_suggestions_are_kept_and_reported(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, "Письмо от Kbeta Group, тел. 8 701 123 45 67.")
    with_suggestion(document, analysis, "Kbeta Group")
    result = anonymize(document, analysis)
    assert result.text == "Письмо от Kbeta Group, тел. [PHONE_NUMBER_001]."
    assert result.report.suggestions_kept == 1
    assert result.report.pending_redacted == 1
    assert [w.code for w in result.report.warnings] == ["suggestions_kept"]
    assert result.report.warnings[0].count == 1
    assert "Kbeta" not in result.report.model_dump_json()
    assert result.report.verification.passed  # kept on purpose, not a leak


def test_suggestions_do_not_block_the_fail_policy(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, "Письмо от Kbeta Group, тел. 8 701 123 45 67.")
    with_suggestion(document, analysis, "Kbeta Group")
    set_status_where(analysis, ReviewStatus.APPROVED, entity_type="PHONE_NUMBER")
    result = anonymize(document, analysis, pending=PendingPolicy.FAIL)
    assert "Kbeta Group" in result.text


def test_an_approved_suggestion_is_replaced(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, "Kbeta Group пишет. Снова Kbeta Group.")
    with_suggestion(document, analysis, "Kbeta Group")
    first = analysis.entities[0]
    assert set_status_everywhere(analysis, first.id, ReviewStatus.APPROVED) == 2
    result = anonymize(document, analysis)
    assert result.text == "[ORGANIZATION_001] пишет. Снова [ORGANIZATION_001]."
    assert result.report.suggestions_kept == 0


def test_verification_finds_a_quoted_organization_left_behind(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import default_scanners, verify_output

    report = verify_output(
        "Договор с ТОО «Бета Сервис» подписан.", [], [], default_scanners(["ORGANIZATION"])
    )
    assert not report.passed
    # An organization's name is matched case-sensitively: the word, not the name.
    document, analysis = analyze(deterministic, "ТОО «Роза» и роза в вазе.")
    result = anonymize(document, analysis)
    assert result.text == "[ORGANIZATION_001] и роза в вазе."
    assert result.report.verification.passed


@pytest.mark.parametrize(
    ("value", "entity_type", "left"),
    [
        # The next cell of a table begins right under the number.
        ("+7 701 123 45 67", "PHONE_NUMBER", "+7 701 123 45\n67\n450000"),
        ("+7 701 123 45 67", "PHONE_NUMBER", "390000\n8 (701) 123-45-67 450000"),
        ("87011234567", "PHONE_NUMBER", "100\n+7 701\n123 45 67\n200"),
        ("920812300452", "KZ_IIN", "450000\n920812\n300452\n1"),
        ("4111 1111 1111 1111", "PAYMENT_CARD", "12\n4111111111111111\n12"),
    ],
)
def test_a_replaced_number_among_other_numbers_is_a_residual(
    deterministic: Analyzer, value: str, entity_type: str, left: str
) -> None:
    from engine.core.verification.residual import verify_output

    label = {"PHONE_NUMBER": "тел.", "KZ_IIN": "ИИН", "PAYMENT_CARD": "карта"}[entity_type]
    _, analysis = analyze(deterministic, f"{label} {value}.")
    entity = next(e for e in analysis.entities if e.entity_type == entity_type)
    assert verify_output(left, [entity], [], []).residual_by_type == {entity_type: 1}


def test_numbers_that_only_end_alike_are_no_residual(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import verify_output

    _, analysis = analyze(deterministic, "тел. +7 701 123 45 67.")
    entity = next(e for e in analysis.entities if e.entity_type == "PHONE_NUMBER")
    output = "+7 702 123 45 67\n1234567\n701 123 45 678\n5701 123 45 67"
    assert verify_output(output, [entity], [], []).residual_by_type == {}


def test_a_replaced_value_over_a_line_break_is_replaced_or_a_residual(
    deterministic: Analyzer,
) -> None:
    text = "ТОО «Ромашка Тест», a.kim@example.com.\n\nТОО «Ромашка\nТест», a.kim@exam\nple.com."
    document, analysis = analyze(deterministic, text)
    assert [e.entity_type for e in analysis.entities] == ["ORGANIZATION", "EMAIL_ADDRESS"] * 2
    result = anonymize(document, analysis)
    assert result.report.verification.passed
    line = "[ORGANIZATION_001], [EMAIL_ADDRESS_001]."
    assert result.text == f"{line}\n\n{line}"
    # Left in the output, they are residuals.
    analysis.entities = analysis.entities[:2]
    report = anonymize(document, analysis).report.verification
    assert report.residual_by_type == {"ORGANIZATION": 1, "EMAIL_ADDRESS": 1}


def test_every_spelling_of_a_replaced_value_is_checked(deterministic: Analyzer) -> None:
    from engine.core.verification.residual import verify_output

    # One organization, two spellings: the first one is gone, the second is not.
    _, analysis = analyze(deterministic, "ТОО «Ромашка Тест» и «Ромашка Тест» ЖШС.")
    first, second = analysis.entities
    assert first.suggested_replacement == second.suggested_replacement
    report = verify_output(second.original_text, [first, second], [], [])
    assert report.residual_by_type == {"ORGANIZATION": 1}
    report = verify_output(
        f"{first.original_text}, {second.original_text}", [first, second], [], []
    )
    assert report.residual_by_type == {"ORGANIZATION": 1}  # one value


def test_a_value_over_two_paragraphs_is_replaced(deterministic: Analyzer) -> None:
    document, analysis = analyze(
        deterministic, "Поставщик: ТОО «Ромашка Тест».\n\nТОО «Ромашка\n\nТест»\n\nДОГОВОР"
    )
    result = anonymize(document, analysis)
    assert result.report.verification.passed
    label = "[ORGANIZATION_001]"
    assert result.text == f"Поставщик: {label}.\n\n{label}\n\n{label}\n\nДОГОВОР"
    # Left in the output, it is a residual.
    analysis.entities = [e for e in analysis.entities if e.whole_text is None]
    report = anonymize(document, analysis).report.verification
    assert report.residual_by_type == {"ORGANIZATION": 1}


def test_keeping_a_value_keeps_its_pieces(deterministic: Analyzer) -> None:
    document, analysis = analyze(
        deterministic, "Поставщик: ТОО «Ромашка Тест».\n\nТОО «Ромашка\n\nТест»"
    )
    assert set_status_everywhere(analysis, analysis.entities[1].id, ReviewStatus.REJECTED) == 3
    result = anonymize(document, analysis)
    assert result.text == document.text
    assert result.report.verification.passed


VEHICLE = (
    "Госномер 123 AB 02, ПТС 78 УВ 345678.\n\n"
    "Автомашина стоит, 123АВ02 на бампере, 123-ab-02 в акте.\n\n"
    "Документ 78ув345678 приложен."
)


def test_a_vehicles_number_is_replaced_however_it_is_written(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, VEHICLE)
    result = anonymize(document, analysis)
    assert result.text == (
        "Госномер [VEHICLE_PLATE_001], ПТС [VEHICLE_CERTIFICATE_001].\n\n"
        "Автомашина стоит, [VEHICLE_PLATE_001] на бампере, [VEHICLE_PLATE_001] в акте.\n\n"
        "Документ [VEHICLE_CERTIFICATE_001] приложен."
    )
    assert result.report.verification.passed


@pytest.mark.parametrize("copy", ["123АВ02", "123-ab-02", "123\u00a0AB\n02", "123\nAB\n02"])
def test_a_plate_left_in_another_spelling_fails_the_check(
    deterministic: Analyzer, copy: str
) -> None:
    _, analysis = analyze(deterministic, "Госномер 123 AB 02")
    report = verify_output(f"Осталось: {copy}.", analysis.entities, [], [])
    assert not report.passed
    assert report.residual_by_type == {"VEHICLE_PLATE": 1}


@pytest.mark.parametrize("other", ["1123AB02", "123AB021", "123 AB 03", "123, AB, 02"])
def test_other_numbers_are_not_the_plate(deterministic: Analyzer, other: str) -> None:
    _, analysis = analyze(deterministic, "Госномер 123 AB 02")
    assert verify_output(f"Осталось: {other}.", analysis.entities, [], []).passed


def test_a_plate_added_by_hand_is_marked_in_every_spelling() -> None:
    analyzer = Analyzer(EngineSettings(ner_languages=frozenset()), kazakh_ner_factory=None)
    document, analysis = analyze(analyzer, "стоит 123 HB 02 и 123НВ02, рядом 124 HB 02.")
    assert analysis.entities == []
    assert add_manual_entity(document, analysis, "123 HB 02", "VEHICLE_PLATE") == 2
    text = anonymize(document, analysis).text
    assert text == "стоит [VEHICLE_PLATE_001] и [VEHICLE_PLATE_001], рядом 124 HB 02."


def test_a_plate_kept_by_the_reviewer_stays_in_every_spelling(deterministic: Analyzer) -> None:
    document, analysis = analyze(deterministic, VEHICLE)
    plate = next(e for e in analysis.entities if e.entity_type == "VEHICLE_PLATE")
    set_status_everywhere(analysis, plate.id, ReviewStatus.REJECTED)
    result = anonymize(document, analysis)
    assert "123 AB 02" in result.text
    assert "123АВ02" in result.text
    assert result.report.verification.passed


@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_hiding_a_name_makes_no_new_plate(deterministic: Analyzer, mode: AnonymizationMode) -> None:
    # "Автомобиль" is too far from the second number, and comes near once the first is out.
    text = "Автомобиль " + "и ещё длинный список, " * 4 + "123 ABC 02, 150 AT 10."
    document, analysis = analyze(deterministic, text)
    assert [e.original_text for e in analysis.entities] == ["123 ABC 02"]
    assert anonymize(document, analysis, mode=mode).report.verification.passed
