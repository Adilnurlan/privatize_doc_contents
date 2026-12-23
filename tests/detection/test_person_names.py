"""Names in their grammatical forms: readings, same person, other forms. Invented names."""

from __future__ import annotations

import pytest

from engine.core.detection.person_names import (
    NameReading,
    compatible,
    kazakh_forms,
    other_forms,
    readings,
    same_person,
    skeleton,
    surname_forms,
)


def _parts(text: str) -> set[tuple[str | None, str | None, str | None, str | None]]:
    return {(r.surname, r.given, r.patronymic, r.sex) for r in readings(text)}


@pytest.mark.parametrize(
    ("text", "surname", "given", "patronymic", "sex"),
    [
        ("Сапаров Ержан Болатович", "сапаров", "ержан", "болат", "m"),
        ("Сапарова Ержана Болатовича", "сапаров", "ержан", "болат", "m"),
        ("Сапаровым Ержаном Болатовичем", "сапаров", "ержан", "болат", "m"),
        ("Рахимовой Айгерим Бауржановны", "рахимова", "айгерим", "бауржан", "f"),
        ("Петрову Марину Сергеевну", "петрова", "марина", "серге", "f"),
        ("Олжас Дүйсенбеков", "дуйсенбеков", "олжас", None, "m"),
        ("Смирнов Павел", "смирнов", "павел", None, "m"),
        ("Иванов Илья", "иванов", "илья", None, "m"),
        ("Льву Корнилову", "корнилов", "лев", None, "m"),
        ("Залесской Дарьи", "залесская", "дарья", None, "f"),
        ("Есенова Ақмарал Жәнібекқызы", "есенова", "акмарал", "жанибек", "f"),
        ("Нұрлан Сәрсенбаевтың", "сарсенбаев", "нурлан", None, "m"),
        ("Данияр Әлиевке", "алиев", "данияр", None, "m"),
        ("Нұрланова Балжанға", "нурланова", "балжан", None, "f"),
    ],
)
def test_one_reading(text: str, surname: str, given: str, patronymic: str | None, sex: str) -> None:
    assert _parts(text) == {(surname, given, patronymic, sex)}


def test_patronymics_compare_by_the_fathers_name() -> None:
    assert {r.patronymic for r in readings("Ержанов Ержан Асхатұлы")} == {"асхат"}
    assert {r.patronymic for r in readings("Ержанов Ержан Асхатович")} == {"асхат"}
    assert {r.patronymic for r in readings("Есеновой Акмарал Жанибековны")} == {"жанибек"}
    assert {r.patronymic for r in readings("Ильину Ивану Ильичу")} == {"иль"}


def test_kazakh_ending_or_not() -> None:
    # "-ге" may end a name ("Ақерке"): both readings are kept.
    assert ("нурланова", "айгерим", None, "f") in _parts("Нұрланова Айгерімге")
    assert ("сапарова", "акерке", None, "f") in _parts("Сапарова Ақерке")
    assert _parts("Сәрсенбаев Нұрлан") == {("сарсенбаев", "нурлан", None, "m")}
    # A Kazakh letter in the ending: Ким, not Кимнің.
    assert {r.surname for r in readings("Роман Кимнің")} == {"ким", "роман"}


def test_ambiguous_surname_keeps_both_readings() -> None:
    # A man in the genitive, or a woman.
    assert {r.surname for r in readings("Есенова А.Ж.")} == {"есенов", "есенова"}
    assert {(r.given_initial, r.patronymic_initial) for r in readings("Есенова А.Ж.")} == {
        ("а", "ж")
    }


def test_initials_before_and_spaced() -> None:
    for text in ("Е.Б. Сапаров", "Е. Б. Сапаров", "Сапаров Е.Б."):
        found = readings(text)
        assert {(r.surname, r.given_initial, r.patronymic_initial) for r in found} == {
            ("сапаров", "е", "б")
        }


@pytest.mark.parametrize("text", ["", "сапаров ержан", "Один Два Три Четыре", "42"])
def test_not_a_name(text: str) -> None:
    assert readings(text) == []


def test_latin_names_keep_both_orders() -> None:
    assert {r.surname for r in readings("Laura Bennett")} == {"bennett", "laura"}
    assert {r.surname for r in readings("Bennett, Laura")} == {"bennett"}
    assert {r.surname for r in readings("Laura Bennett's")} == {"bennett", "laura"}


def test_same_person() -> None:
    full = readings("Сапаров Ержан Болатович")[0]
    assert same_person(full, readings("Сапарову Е.Б.")[0])
    assert same_person(full, readings("Ержан Болатович")[0])
    assert same_person(readings("Сәрсенбаев Нұрлан")[0], readings("Сарсенбаеву Нурлану")[0])


def test_never_the_same_person() -> None:
    man, woman = readings("Есенов Арман")[0], readings("Есенова Айгуль")[0]
    assert not same_person(man, woman)
    assert not same_person(readings("Иванов И.П.")[0], readings("Иванов И.С.")[0])
    assert not same_person(readings("Иванов Иван")[0], readings("Иванов Пётр")[0])
    # Nothing shared but an initial.
    assert not same_person(NameReading(given_initial="и"), NameReading(given_initial="и"))


def test_compatible_ignores_missing_parts() -> None:
    assert compatible(NameReading(surname="иванов"), NameReading(given="иван"))
    assert not compatible(NameReading(sex="m"), NameReading(sex="f"))


def test_other_forms_of_a_russian_name() -> None:
    forms = other_forms("Сапаров Ержан Болатович")
    assert {
        "Сапарову Ержану Болатовичу",
        "Сапаровым Ержаном Болатовичем",
        "Ержан Болатович Сапаров",
        "Сапаров Е.Б.",
        "Сапарова Е.Б.",
        "Е. Б. Сапарову",
        "Е.Б. Сапаровым",
        "Ержан Болатович Сапаровтың",
    } <= forms
    assert "Сапаров Ержан Болатович" not in forms


def test_other_forms_of_a_woman_and_of_a_kazakh_name() -> None:
    forms = other_forms("Есенова Ақмарал")
    assert {"Есеновой Ақмарал", "Ақмарал Есеновой", "А. Есеновой", "Ақмарал Есеноваға"} <= forms
    # A woman's name ending in a consonant does not decline.
    assert "Есеновой Ақмаралу" not in forms
    assert "Асқар Сәрсенбаевтың" in other_forms("Сәрсенбаев Асқар")


def test_other_forms_of_short_and_latin_names() -> None:
    assert other_forms("Сапаров") == set()
    assert other_forms("Сапаров Е.Б.") == set()
    assert other_forms("Laura Bennett") == {"L. Bennett"}


def test_surname_forms() -> None:
    assert {"Сапарова", "Сапарову", "Сапаровым", "Сапаровтың", "Сапаровқа"} <= surname_forms(
        "Сапаров Ержан"
    )
    assert {"Есеновой", "Есенову", "Есенованың"} <= surname_forms("Есенова Ақмарал")
    # A surname that is not -ов / -ин / -ский: too often another word.
    assert surname_forms("Ким Олег") == set()
    assert surname_forms("Laura Bennett") == set()


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("Сәрсенбаев", {"Сәрсенбаевтың", "Сәрсенбаевқа", "Сәрсенбаевпен"}),
        ("Әлиев", {"Әлиевтің", "Әлиевке"}),
        ("Асқар", {"Асқардың", "Асқарға", "Асқармен"}),
        ("Ержан", {"Ержанның", "Ержанға", "Ержаннан"}),
        ("Айгерім", {"Айгерімнің", "Айгерімге"}),
        ("Есенова", {"Есенованың", "Есеноваға", "Есенованы"}),
    ],
)
def test_kazakh_forms(word: str, expected: set[str]) -> None:
    assert expected <= kazakh_forms(word)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Сәрсенбаев", "Sarsenbayev"),
        ("Särsenbaev", "Сарсенбаев"),
        ("Рахымов", "Rakhimov"),
        ("Rahymov", "Рахимов"),
        ("Бауыржан", "Baurzhan"),
        ("Гүлнара", "Гульнара"),
        ("Ысқақов", "Iskakov"),
        ("Данияр", "Daniyar"),
        ("Жәнібек", "Janibek"),
        ("Ерлан", "Yerlan"),
        ("Григорьев", "Grigoryev"),
        ("İlias", "Ильяс"),
        ("Чингиз", "Tşiñgiz"),
    ],
)
def test_one_name_in_several_spellings(a: str, b: str) -> None:
    assert skeleton(a) == skeleton(b)


@pytest.mark.parametrize(("a", "b"), [("Есенов", "Есенова"), ("Ахметов", "Ахмедов")])
def test_different_names_stay_different(a: str, b: str) -> None:
    assert skeleton(a) != skeleton(b)


def test_latin_names_read_in_cyrillic_when_kazakh_or_russian() -> None:
    assert _parts("Zarına Toqtarovanyń") == {("токтарова", "зарина", None, "f")}
    # In 2018 letters "sh" is ш and "s"+"h" is сх alike: "Ashat" (Асхат) reads Ашат.
    assert ("кенжебаев", "ашат", "марат", "m") in _parts("Kenjebaev Ashat Maratuly")
    # An English name stays as it is.
    assert {r.surname for r in readings("Steven Turner")} == {"steven", "turner"}
