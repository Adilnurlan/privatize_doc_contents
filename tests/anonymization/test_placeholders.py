import pytest

from engine.core.anonymization.placeholders import assign_placeholders, normalization_key
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document


@pytest.mark.parametrize(
    ("entity_type", "a", "b"),
    [
        ("PHONE_NUMBER", "8 701 123 45 67", "+7 (701) 123-45-67"),
        ("PHONE_NUMBER", "+7 701 123 45\n67", "+7 701 123 45 67"),
        ("EMAIL_ADDRESS", "Ivan@Mail.KZ", "ivan@mail.kz"),
        ("IP_ADDRESS", "2001:0db8:0000:0000:0000:0000:0000:0001", "2001:db8::1"),
        ("PERSON", "Семён  Пётров", "семен петров"),
        ("PERSON", "Иванов И.И.", "Иванов И. И."),
        ("KZ_IIN", "900101300126", "900101300126"),
        ("KZ_BIN", "170540005616", "170540005616"),
        ("KZ_IBAN", "KZ89 998K ZT00 0001 2345", "kz89998kzt0000012345"),
        ("KZ_IBAN", "KZ89 998K ZT00\n0001 2345", "KZ89998KZT0000012345"),
        ("PAYMENT_CARD", "4111 1111 1111 1111", "4111-1111-1111-1111"),
        ("BIC", "PRMRKZKAXXX", "PRMRKZKA"),
        ("BIC", "3010 1810 5000 0000 0345", "30101810500000000345"),
        ("KZ_IIN", "900101 300126", "900101300126"),
        ("KZ_PASSPORT", "N 12345678", "N12345678"),
        ("KZ_ID_CARD", "012 345 678", "012345678"),
        ("KZ_ID_CARD", "12345678", "012345678"),  # a spreadsheet number
        ("RU_PASSPORT", "45 06 № 123456", "4506 123456"),
        ("RU_SNILS", "123-456-789 64", "12345678964"),
        ("RU_INN", " 1234567894", "1234567894"),
        ("RU_OGRN", "1024501234560", "1024501234560 "),
        ("RU_BANK_ACCOUNT", "40817 810 3 1234 5678901", "40817810312345678901"),
        ("VEHICLE_PLATE", "123 ABC 02", "123авс02"),  # Latin, Cyrillic
        ("VIN", "XTA 210990 Y2765499", "XTA210990Y2765499"),
        ("VEHICLE_CERTIFICATE", "AB № 12345678", "AB12345678"),
        ("DATE_OF_BIRTH", "12.08.1992", "12 августа 1992"),
        ("DATE_OF_BIRTH", "1992-08-12", "12/08/1992"),
        ("DATE_OF_BIRTH", "1992 жылғы 12 тамыз", "12 August 1992"),
        ("DATE_OF_BIRTH", "1960", " 1960 "),
        ("DATE_OF_BIRTH", "март 1998", "March 1998"),
        ("DATE_OF_BIRTH", "12.08.1992 г.", "12.08.1992"),
        ("ORGANIZATION", "ТОО «Ромашка-\nТест»", "ТОО «Ромашка-Тест»"),
        ("PERSON", "Анна Иванова-\n Петрова", "Анна Иванова-Петрова"),
    ],
)
def test_equivalent_values_share_a_key(entity_type: str, a: str, b: str) -> None:
    assert normalization_key(entity_type, a) == normalization_key(entity_type, b)


def test_different_values_differ() -> None:
    assert normalization_key("PERSON", "Иванов") != normalization_key("PERSON", "Иванова")
    # A year is not the full date in that year.
    assert normalization_key("DATE_OF_BIRTH", "1992") != normalization_key(
        "DATE_OF_BIRTH", "12.08.1992"
    )


def _entities(text: str, items: list[tuple[str, str, int]]) -> list[DetectedEntity]:
    doc = build_text_document(text)
    result = []
    for value, entity_type, occurrence in items:
        start = -1
        for _ in range(occurrence + 1):
            start = text.index(value, start + 1)
        block = next(b for b in doc.blocks if b.offset <= start < b.offset + len(b.text))
        local = start - block.offset
        result.append(
            DetectedEntity(
                entity_type=entity_type,
                original_text=value,
                block_id=block.id,
                start=local,
                end=local + len(value),
                score=0.9,
                language=Language.RU,
                location=doc.location(block.id, local),
                detection_method=DetectionMethod.NER,
                recognizer="test",
            )
        )
    return result


def test_numbering_is_consistent_and_by_first_appearance() -> None:
    text = "Пётр звонил Анне.\n\nАнна ответила: звони Пётр, тел. 8 701 123 45 67 или +77011234567"
    doc = build_text_document(text)
    entities = _entities(
        text,
        [
            ("Анне", "PERSON", 0),
            ("Пётр", "PERSON", 0),
            ("Анна", "PERSON", 0),
            ("Пётр", "PERSON", 1),
            ("8 701 123 45 67", "PHONE_NUMBER", 0),
            ("+77011234567", "PHONE_NUMBER", 0),
        ],
    )
    assert assign_placeholders(entities, doc) == []
    got = {(e.original_text, e.block_id): e.suggested_replacement for e in entities}
    assert got[("Пётр", "b1")] == got[("Пётр", "b2")] == "[PERSON_001]"
    assert got[("Анне", "b1")] == "[PERSON_002]"
    # A first name alone, with no full name to join, is its own placeholder in each form.
    assert got[("Анна", "b2")] == "[PERSON_003]"
    assert got[("8 701 123 45 67", "b2")] == got[("+77011234567", "b2")] == "[PHONE_NUMBER_001]"


def test_numbers_already_in_text_are_skipped() -> None:
    text = "См. [PERSON_001] выше. Пётр согласен."
    doc = build_text_document(text)
    entities = _entities(text, [("Пётр", "PERSON", 0)])
    warnings = assign_placeholders(entities, doc)
    assert entities[0].suggested_replacement == "[PERSON_002]"
    assert [w.code for w in warnings] == ["placeholder_collision"]
