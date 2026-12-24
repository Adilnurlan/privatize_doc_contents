"""The mapping of an export and restoring an answer (Phase 5, step 2). Invented values."""

from __future__ import annotations

from engine.config import EngineSettings
from engine.core.anonymization.mapping import MappingEntry, restore
from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.models import ReviewStatus
from engine.core.pipeline.documents import export_document, load_document
from engine.parsers.base import SourceFile
from tests.api.helpers import deterministic

TEXT = (
    "Клиент: ИИН 900101300126, тел. 8 701 123 45 67.\n"
    "Повторно: ИИН 900101300126. Почта a.kim@example.kz.\n"
)


def _export(mode: AnonymizationMode = AnonymizationMode.PLACEHOLDER, override: bool = False):  # type: ignore[no-untyped-def]
    loaded = load_document(SourceFile("a.txt", TEXT.encode()))
    analysis = deterministic(EngineSettings()).analyze(loaded.document)
    if override:
        email = next(e for e in analysis.entities if e.entity_type == "EMAIL_ADDRESS")
        email.status = ReviewStatus.APPROVED
        email.replacement_override = "почта клиента"
    return export_document(loaded, analysis, mode)


def test_the_mapping_holds_what_the_output_no_longer_does() -> None:
    outcome = _export()
    by_type = {e.entity_type: e for e in outcome.mapping}
    assert by_type["KZ_IIN"].originals == ("900101300126",)  # two occurrences, one entry
    assert by_type["PHONE_NUMBER"].originals == ("8 701 123 45 67",)
    output = outcome.data.decode()
    for entry in outcome.mapping:
        assert entry.placeholder in output
        for original in entry.originals:
            assert original not in output
    assert "900101300126" not in repr(outcome)  # nor in its repr


def test_a_blackout_has_no_mapping() -> None:
    assert _export(AnonymizationMode.BLACKOUT).mapping == ()


def test_a_replacement_typed_in_review_is_not_mapped() -> None:
    outcome = _export(override=True)
    assert "почта клиента" in outcome.data.decode()
    assert all(e.entity_type != "EMAIL_ADDRESS" for e in outcome.mapping)


ENTRIES = (
    MappingEntry("[PERSON_001]", "PERSON", ("Сапаров Ержан", "Сапарову Ержану")),
    MappingEntry("[KZ_IIN_001]", "KZ_IIN", ("900101300126",)),
)


def test_restore_puts_the_first_form_back() -> None:
    answer = "[PERSON_001] (ИИН [KZ_IIN_001]) должен подписать. [PERSON_001] согласен."
    result = restore(answer, ENTRIES)
    assert result.text == (
        "Сапаров Ержан (ИИН 900101300126) должен подписать. Сапаров Ержан согласен."
    )
    assert result.restored == 3
    assert result.several_forms == 1
    assert result.unknown == ()
    assert "Сапаров" not in repr(result)


def test_restore_lists_placeholders_it_does_not_know() -> None:
    result = restore("[PERSON_002] и [EMAIL_ADDRESS_7], но не [обычные скобки].", ENTRIES)
    assert result.text == "[PERSON_002] и [EMAIL_ADDRESS_7], но не [обычные скобки]."
    assert result.restored == 0
    assert result.unknown == ("[EMAIL_ADDRESS_7]", "[PERSON_002]")


def test_restore_leaves_text_without_placeholders() -> None:
    assert restore("Ничего нет.", ENTRIES).text == "Ничего нет."
