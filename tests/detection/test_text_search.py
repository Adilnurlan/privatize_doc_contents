import pytest
import regex
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.core.text_search import BlockIndex, Respaced, WordIndex

ALPHABET = st.sampled_from(list("аАbB +7-.@_ё\n"))


def regex_spans(text: str, value: str, ignore_case: bool) -> set[tuple[int, int]]:
    """The reference: every position where VALUE matches between non-word characters
    (letters and digits; an underscore separates words)."""
    flags = regex.IGNORECASE if ignore_case else 0
    pattern = regex.compile(rf"(?<![^\W_]){regex.escape(value)}(?![^\W_])", flags)
    return {m.span() for m in pattern.finditer(text, overlapped=True)}


@settings(max_examples=400)
@given(st.text(ALPHABET, max_size=40), st.text(ALPHABET, min_size=1, max_size=6), st.booleans())
def test_word_index_finds_exactly_what_the_regex_finds(
    text: str, value: str, ignore_case: bool
) -> None:
    assert set(WordIndex(text).find(value, ignore_case)) == regex_spans(text, value, ignore_case)


def test_values_without_letters_or_digits_overlap_too() -> None:
    # Found by the property test: the fallback search missed the second "@@".
    assert set(WordIndex("@@@").find("@@")) == {(0, 2), (1, 3)}


def test_examples() -> None:
    index = WordIndex("Иванов и Иван, +7 701 123; Ли ли a.kim@Gmail.com")
    assert list(index.find("Иван")) == [(9, 13)]  # not inside "Иванов"
    assert list(index.find("+7 701")) == [(15, 21)]  # starts with a non-word character
    assert list(index.find("Ли")) == [(27, 29)]  # case-sensitive
    assert index.contains("A.KIM@gmail.com", ignore_case=True)
    assert index.contains("kim@gmail.com", ignore_case=True)  # "." is a boundary
    assert not index.contains("im@gmail.com", ignore_case=True)  # inside "kim"
    assert not index.contains("Петров")


def test_block_index_never_matches_across_blocks() -> None:
    index = BlockIndex(["Иван", "Петров", "Иван Петров"])
    assert list(index.find("Иван Петров")) == [(2, 0, 11)]
    assert list(index.find("Петров")) == [(1, 0, 6), (2, 5, 11)]


def test_values_with_a_common_first_word_take_linear_time() -> None:
    import time

    values = [f"+7 701 {1000000 + i}" for i in range(5000)]
    index = WordIndex(" ".join(values))
    began = time.perf_counter()
    assert sum(len(list(index.find(v))) for v in values) == 5000
    assert time.perf_counter() - began < 2.0


@pytest.mark.parametrize(
    ("text", "value", "found"),
    [
        ("ТОО «Ромашка\nТест» и", "ТОО «Ромашка Тест»", ["ТОО «Ромашка\nТест»"]),
        ("a\nИванов \r\n Иван\nb", "Иванов Иван", ["Иванов \r\n Иван"]),
        ("Иванов\nИван\nПетрович.", "Иванов Иван Петрович", ["Иванов\nИван\nПетрович"]),
        ("Иванов\n\nИван", "Иванов Иван", []),  # a blank line parts paragraphs
        ("Иванов Иван\nПетрович", "Иванов Иван", []),  # no break inside: WordIndex finds it
        ("Иванов\nИванович", "Иванов Иван", []),
        ("x\ny\nИванов\nИван", "Иванов Иван", ["Иванов\nИван"]),
        ("Иванов\u00a0Иван, Иванов  Иван", "Иванов Иван", ["Иванов\u00a0Иван", "Иванов  Иван"]),
        # The value itself may have been found with a break or a no-break space.
        ("Иванов Иван\nПетрович", "Иванов\nИван", ["Иванов Иван"]),
        ("Иванов Иван", "Иванов\u00a0Иван", ["Иванов Иван"]),
    ],
)
def test_values_with_other_spaces(text: str, value: str, found: list[str]) -> None:
    assert [text[s:e] for s, e in Respaced(text).find(value)] == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("(a.kim@exam\nple.com), да", ["a.kim@exam\nple.com"]),
        ("почта A.Kim@example.\ncom.", ["A.Kim@example.\ncom"]),
        ("a.kim@\r\n  example.com", ["a.kim@\r\n  example.com"]),
        ("a.kim@example.com\nда", []),
        ("xa.kim@exam\nple.com", []),
        ("a.kim@exam\n\nple.com", []),
    ],
)
def test_an_address_cut_by_a_line_break(text: str, found: list[str]) -> None:
    assert [text[s:e] for s, e in Respaced(text).find_token("a.kim@example.com")] == found


def test_a_line_break_that_ends_a_cell_is_no_space() -> None:
    text = "Иванов\nИван\nИванов\u00a0Иван"
    found = Respaced(text, lines=False).find("Иванов Иван")
    assert [text[s:e] for s, e in found] == ["Иванов\u00a0Иван"]


def test_a_value_over_blocks_is_found_as_its_pieces() -> None:
    texts = ["Продавец Иванов ", "Иван", "Петрович и", "Иванов", "Иван Петрович"]
    follows = [False, True, True, True, False]  # the last block is another text
    index = BlockIndex(texts, follows)
    pieces = [(0, 9, 15), (1, 0, 4), (2, 0, 8)]
    assert list(index.find_respaced("Иванов Иван Петрович")) == [tuple(pieces)]
    assert [texts[n][s:e] for n, s, e in pieces] == ["Иванов", "Иван", "Петрович"]
    assert list(BlockIndex(texts).find_respaced("Иванов Иван Петрович")) == []


def test_wrapped_values_in_blocks() -> None:
    index = BlockIndex(["нет", "x\nИванов\nИван", "Иванов", "Иван", "Иванов\nИван y"])
    assert list(index.find_respaced("Иванов Иван")) == [((1, 2, 13),), ((4, 0, 11),)]
