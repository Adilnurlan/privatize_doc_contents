import regex
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.core.text_search import BlockIndex, WordIndex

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
