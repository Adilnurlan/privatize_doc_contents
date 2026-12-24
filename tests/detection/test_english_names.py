"""Name forms in Latin letters the English model misses (Phase 4, step 8). Invented names."""

from __future__ import annotations

import pytest

from engine.recognizers.english.names import (
    GreetingNameRecognizer,
    LatinSurnameRecognizer,
    MiddleInitialRecognizer,
)
from engine.recognizers.ner.spacy_ner import latin_name_forms, refine_person_span
from tests.detection.helpers import found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Prepared by Sophie B. Martin on Monday.", ["Sophie B. Martin"]),
        ("Contact: James K. Allen-Price, ext. 12", ["James K. Allen-Price"]),
        # Words that label a part of a document or a kind of thing.
        ("See Section B. Terms for details.", []),
        ("Appendix A. Rates and Vitamin B. Sources", []),
        ("Room C. Hall is booked.", []),
        # An initial alone, or a name without one, is not this form.
        ("Signed: J. Allen", []),
        ("Signed: James Allen", []),
    ],
)
def test_middle_initial(text: str, expected: list[str]) -> None:
    assert found(MiddleInitialRecognizer("en"), text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hi Andrew,\nthanks for the files.", ["Andrew"]),
        ("Dear Kate King,\n\nPlease find attached.", ["Kate King"]),
        ("Dear Dr. Lena Moss!", ["Lena Moss"]),
        ("Good morning Paul,", ["Paul"]),
        ("  Hello Nina", ["Nina"]),
        # Greetings of a group, a role or nobody in particular.
        ("Dear Sir,", []),
        ("Dear Sir or Madam,", []),
        ("Hi team,", []),
        ("Hello everyone!", []),
        ("Dear Valued Customer,", []),
        # Only at the start of a line, and only before a comma, "!" or the line's end.
        ("I said hi Andrew, then left.", []),
        ("Hi Andrew and Kate, welcome.", []),
        ("hi thanks for the update,", []),
        ("DEAR KATE,", []),
    ],
)
def test_greeting(text: str, expected: list[str]) -> None:
    assert found(GreetingNameRecognizer("en"), text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Our new hire Marat Kasymov starts Monday.", ["Marat Kasymov"]),
        (
            "Approved by Zarina Iskakova and Yuliya Vasileva.",
            ["Zarina Iskakova", "Yuliya Vasileva"],
        ),
        ("Speaker: Daniyar Seitkaliuly", ["Daniyar Seitkaliuly"]),
        ("Ivan Kovalenko joined.", ["Ivan Kovalenko"]),
        # A capitalised word that is not a given name, and a surname ending alone.
        ("Section Ivanov is closed.", []),
        ("Team Petrov won.", []),
        ("Kasymov arrived.", []),
        # English words end in -in, -ina.
        ("The European Registry of Internet Domain Names", []),
        ("Offices in North Carolina and Berlin.", []),
        # Ordinary English words with such endings, written in small letters.
        ("Marat began a seven day review.", []),
    ],
)
def test_latin_surname(text: str, expected: list[str]) -> None:
    assert found(LatinSurnameRecognizer("en"), text) == expected


def _grow(text: str, *names: str) -> list[str]:
    spans = [(text.index(name), text.index(name) + len(name)) for name in names]
    return [text[s:e] for s, e in latin_name_forms(text, spans)]


def test_an_initial_before_the_name_joins_it() -> None:
    assert _grow("Reviewed by E. Williams today.", "Williams") == ["E. Williams"]
    assert _grow("Reviewed by E.R. Williams today.", "Williams") == ["E.R. Williams"]
    # A dot ending a word is not an initial.
    assert _grow("Reviewed by Inc. Williams today.", "Williams") == ["Williams"]


def test_a_middle_initial_and_surname_after_a_given_name_join_it() -> None:
    assert _grow("Signed by Sophie B. Martin.", "Sophie") == ["Sophie B. Martin"]
    # Only after a single given name: a full name is left as it is.
    assert _grow("Signed by Sophie Lane B. Martin.", "Sophie Lane") == ["Sophie Lane"]


def test_surname_first_at_the_start_of_a_line() -> None:
    text = "References:\nRoberts, Mark\nSenior Engineer"
    assert _grow(text, "Mark") == ["Roberts, Mark"]
    assert _grow(text, "Roberts", "Mark") == ["Roberts, Mark"]
    # Not inside a sentence.
    sentence = "We met Roberts, Mark and Anna."
    assert _grow(sentence, "Roberts", "Mark") == ["Roberts", "Mark"]


def test_names_in_cyrillic_are_left_as_they_are() -> None:
    assert _grow("Подписал Б. Сапаров вчера.", "Сапаров") == ["Сапаров"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Sophie Walker's", "Sophie Walker"),
        ("Sophie Walker’s", "Sophie Walker"),
        ("Walker", "Walker"),
    ],
)
def test_a_possessive_is_not_part_of_the_name(value: str, expected: str) -> None:
    text = f"The report is {value} draft."
    start = text.index(value)
    spans = refine_person_span(text, start, start + len(value))
    assert [text[s:e] for s, e in spans] == [expected]
