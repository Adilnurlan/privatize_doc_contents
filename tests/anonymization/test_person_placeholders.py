"""One placeholder per person across the forms of their name; never one for two people.

All names are invented.
"""

from __future__ import annotations

from engine.core.anonymization.placeholders import assign_placeholders, fill_missing_placeholders
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document


def _placeholders(text: str, names: list[str]) -> list[str]:
    """Placeholders of ``names``, found in ``text`` in this order."""
    doc = build_text_document(text)
    entities = _entities(text, names)
    assign_placeholders(entities, doc)
    return [e.suggested_replacement for e in entities]


def _entities(text: str, names: list[str]) -> list[DetectedEntity]:
    doc = build_text_document(text)
    cursor = 0
    result = []
    for name in names:
        start = text.index(name, cursor)
        cursor = start + len(name)
        block = next(
            b for b in doc.blocks if (b.offset or 0) <= start < (b.offset or 0) + len(b.text)
        )
        local = start - (block.offset or 0)
        result.append(
            DetectedEntity(
                entity_type="PERSON",
                original_text=name,
                block_id=block.id,
                start=local,
                end=local + len(name),
                score=0.9,
                language=Language.RU,
                location=doc.location(block.id, local),
                detection_method=DetectionMethod.NER,
                recognizer="test",
            )
        )
    return result


def test_forms_of_one_person_share_a_placeholder() -> None:
    names = [
        "Сапаров Ержан Болатович",
        "Сапарова Ержана Болатовича",
        "Сапаров Е.Б.",
        "Е. Б. Сапарову",
        "Ержан Болатович",
        "Сапаровым",
        "Ержан Сапаровтың",
    ]
    text = "\n".join(f"{n} — строка." for n in names)
    assert set(_placeholders(text, names)) == {"[PERSON_001]"}


def test_russian_and_kazakh_patronymics_are_one() -> None:
    names = ["Ержанов Ержан Асхатұлы", "Ержанов Ержан Асхатович", "Ержанов Е.А."]
    text = ", ".join(names)
    assert set(_placeholders(text, names)) == {"[PERSON_001]"}


def test_husband_and_wife_are_two_people() -> None:
    names = ["Есенов Арман Жанович", "Есенова Айгуль Сериковна", "Есенову А.Ж.", "Есеновой А.С."]
    text = "; ".join(names)
    assert _placeholders(text, names) == [
        "[PERSON_001]",
        "[PERSON_002]",
        "[PERSON_001]",
        "[PERSON_002]",
    ]


def test_a_surname_with_two_people_links_to_neither() -> None:
    names = ["Иванов Иван Петрович", "Иванов Илья Сергеевич", "Иванов И.", "Иванов"]
    text = "; ".join(names)
    got = _placeholders(text, names)
    assert len(set(got)) == 4


def test_genitive_or_feminine_is_decided_by_the_document() -> None:
    # "Иванова И.И." is Иванов in the genitive, or a woman. With only the man in the
    # document, it is him; with both, neither.
    text = "Иванов Иван Ильич; подпись: Иванова И.И."
    assert len(set(_placeholders(text, ["Иванов Иван Ильич", "Иванова И.И."]))) == 1
    text = "Иванов Иван Ильич, Иванова Ирина Игоревна; подпись: Иванова И.И."
    got = _placeholders(text, ["Иванов Иван Ильич", "Иванова Ирина Игоревна", "Иванова И.И."])
    assert len(set(got)) == 3
    # A surname alone is decided by nothing: "Иванова" stays apart.
    text = "Иванов Иван Ильич; Иванова"
    assert len(set(_placeholders(text, ["Иванов Иван Ильич", "Иванова"]))) == 2


def test_greeting_joins_the_one_person_with_those_initials() -> None:
    text = "Кому: Алексееву М.С.\nУважаемый Михаил Сергеевич!"
    assert len(set(_placeholders(text, ["Алексееву М.С.", "Михаил Сергеевич"]))) == 1
    # One initial is not enough.
    text = "Кому: Алексееву М.С.\nМихаил, привет!"
    assert len(set(_placeholders(text, ["Алексееву М.С.", "Михаил"]))) == 2


def test_a_part_joins_only_a_person_who_has_it() -> None:
    # The patronymic of Виктор Васильев is not known: "Виктор Романович" may be another.
    text = "Виктор Васильев. Уважаемый Виктор Романович!"
    assert len(set(_placeholders(text, ["Виктор Васильев", "Виктор Романович"]))) == 2
    text = "Виктор Васильев. Виктор, привет!"
    assert len(set(_placeholders(text, ["Виктор Васильев", "Виктор"]))) == 1


def test_first_name_of_two_people_links_to_neither() -> None:
    text = "Emily Morgan, Emily Clark. Dear Emily,"
    got = _placeholders(text, ["Emily Morgan", "Emily Clark", "Emily"])
    assert len(set(got)) == 3


def test_english_forms() -> None:
    names = ["Laura Bennett", "Bennett, Laura", "L. Bennett", "Laura", "Bennett"]
    text = "; ".join(names)
    assert set(_placeholders(text, names)) == {"[PERSON_001]"}


def test_a_piece_of_a_longer_name_joins_no_one() -> None:
    # "Andrew" of "Walker, Andrew" (found only in part) is not Andrew Williams.
    text = "Andrew Williams; Walker, Andrew; Emma King, Emma S. Collins"
    got = _placeholders(text, ["Andrew Williams", "Andrew", "Emma King", "Emma"])
    assert got[0] != got[1]
    assert got[2] != got[3]


def test_capitals_are_read_and_unreadable_names_keep_their_text_key() -> None:
    text = "ИВАНОВУ ИВАНУ и Иванов Иван"
    assert len(set(_placeholders(text, ["ИВАНОВУ ИВАНУ", "Иванов Иван"]))) == 1
    # Four words are no name the rules read: the key is the folded text, as before.
    text = "Анна Мария Петрова Смит; АННА МАРИЯ ПЕТРОВА СМИТ; Петрова Анна"
    got = _placeholders(
        text, ["Анна Мария Петрова Смит", "АННА МАРИЯ ПЕТРОВА СМИТ", "Петрова Анна"]
    )
    assert got[0] == got[1] != got[2]


def test_a_name_added_by_hand_joins_its_person() -> None:
    text = "Сапаров Ержан Болатович. Подпись: Сапаров Е.Б."
    doc = build_text_document(text)
    entities = _entities(text, ["Сапаров Ержан Болатович", "Сапаров Е.Б."])
    assign_placeholders(entities[:1], doc)
    fill_missing_placeholders(entities, doc)
    assert entities[1].suggested_replacement == entities[0].suggested_replacement


def test_one_name_in_three_scripts_is_one_person() -> None:
    names = [
        "Сәрсенбаев Асқар Қайратұлы",
        "Сарсенбаев Аскар Кайратович",
        "Särsenbaev Asqar",
        "Sársenbaev A.Q.",
        "Askar Sarsenbayev",
        "Asqar Särsenbaevtyñ",
    ]
    text = "; ".join(names)
    assert set(_placeholders(text, names)) == {"[PERSON_001]"}


def test_kazakh_and_russian_spellings_are_one() -> None:
    pairs = [
        ("Рахымова Жанна", "Рахимова Жанна"),
        ("Бауыржан Ысқақов", "Бауржан Искаков"),
        ("Гүлнара Омарова", "Гульнара Омарова"),
        ("Zhanibek Aliev", "Әлиев Жәнібек Маратұлы"),
        ("Kenjebaev Ashat Maratuly", "Kenjebaev A.M."),
    ]
    for a, b in pairs:
        assert len(set(_placeholders(f"{a}; {b}", [a, b]))) == 1, (a, b)


def test_spellings_never_join_two_people() -> None:
    names = ["Есенов Арман", "Esenova Aigerim", "Ахмедов Арман", "Akhmetov Arman"]
    text = "; ".join(names)
    assert len(set(_placeholders(text, names))) == 4
