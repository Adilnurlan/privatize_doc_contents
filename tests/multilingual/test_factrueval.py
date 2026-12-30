"""The FactRuEval-2016 reader on an invented document in the same format."""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.evaluation.factrueval import FormatError, read_document, read_folder

TEXT = "Директор Жан-Пьер Тестов встретился с Иваном Примеровым.\n\nОба выступили."
# id -> token text, in order; 900/901 split "Жан-Пьер" later, like the real devset does.
TOKENS = [
    ("100", "Директор"), ("101", "Жан"), ("900", "-"), ("901", "Пьер"), ("102", "Тестов"),
    ("103", "встретился"), ("104", "с"), ("105", "Иваном"), ("106", "Примеровым"),
    ("107", "."), ("108", "Оба"), ("109", "выступили"), ("110", "."),
]  # fmt: skip


def _write(folder: Path, spans: list[str], objects: list[str], text: str = TEXT) -> None:
    lines, position = [], 0
    for token_id, token in TOKENS:
        position = text.index(token, position)
        lines.append(f"{token_id} {position} {len(token)} {token}")
        position += len(token)
    (folder / "doc_1.txt").write_text(text, encoding="utf-8", newline="\n")
    (folder / "doc_1.tokens").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (folder / "doc_1.spans").write_text("\n".join(spans) + "\n", encoding="utf-8", newline="\n")
    (folder / "doc_1.objects").write_text("\n".join(objects) + "\n", encoding="utf-8", newline="\n")


SPANS = [
    "1 name 9 15 101 2  # 101 102 Жан Тестов",  # "Жан-Пьер Тестов": 900, 901 not listed
    "2 surname 18 6 102 1  # 102 Тестов",
    "3 name 38 6 105 1  # 105 Иваном",
    "4 surname 45 10 106 1  # 106 Примеровым",
    "5 org_descr 0 8 100 1  # 100 Директор",
]


def test_a_person_mention_covers_its_spans(tmp_path: Path) -> None:
    _write(tmp_path, SPANS, ["10 Person 1 2 # Жан-Пьер Тестов", "11 Person 3 4 # Иван Примеров",
                             "12 Org 5 # Директор"])  # fmt: skip
    sample = read_document(tmp_path, "doc_1")
    assert [sample.text[a:b] for a, b, _ in sample.gold] == [
        "Жан-Пьер Тестов",
        "Иваном Примеровым",
    ]
    assert {t for _, _, t in sample.gold} == {"PERSON"}
    assert read_folder(tmp_path) == [sample]


def test_offsets_that_miss_their_tokens_stop_the_reader(tmp_path: Path) -> None:
    shifted = ["1 name 10 8 101 1  # 101 Жан", *SPANS[1:]]
    _write(tmp_path, shifted, ["10 Person 1 2"])
    with pytest.raises(FormatError, match="does not match"):
        read_document(tmp_path, "doc_1")


def test_a_text_read_differently_stops_the_reader(tmp_path: Path) -> None:
    _write(tmp_path, SPANS, ["10 Person 1 2"])
    (tmp_path / "doc_1.txt").write_text("\ufeff" + " " + TEXT, encoding="utf-8", newline="\n")
    with pytest.raises(FormatError, match="not at its offset"):
        read_document(tmp_path, "doc_1")


def test_an_empty_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="no"):
        read_folder(tmp_path)
