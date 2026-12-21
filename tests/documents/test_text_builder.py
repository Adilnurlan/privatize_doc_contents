import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.core.document_ir.models import DocumentIR, TextBlock
from engine.core.document_ir.text_builder import build_text_document, sha256_text


def test_paragraphs_become_blocks_with_offsets_and_lines() -> None:
    text = "First line\nsecond line\n\n\n  Second para  \r\n\r\nThird"
    doc = build_text_document(text, source_name="/Users/someone/secret/report.txt")
    assert [b.text for b in doc.blocks] == ["First line\nsecond line", "Second para", "Third"]
    assert [b.start_line for b in doc.blocks] == [1, 5, 7]
    for block in doc.blocks:
        assert text[block.offset : block.offset + len(block.text)] == block.text
    assert doc.source_name == "report.txt"  # never the full path
    assert doc.content_sha256 == sha256_text(text)


def test_location_is_one_based_line_and_column() -> None:
    doc = build_text_document("Hello\nДорогой Иван,\n\nПока")
    block = doc.blocks[0]
    start = block.text.index("Иван")
    loc = doc.location(block.id, start)
    assert (loc.line, loc.column) == (2, 9)
    second = doc.blocks[1]
    assert doc.location(second.id, 0).line == 4
    assert doc.location(second.id, 0).column == 1


def test_crlf_counts_as_one_line_break() -> None:
    doc = build_text_document("a\r\nb\r\n\r\nc")
    assert doc.blocks[1].start_line == 4
    assert doc.location(doc.blocks[0].id, 3).line == 2


@pytest.mark.parametrize("text", ["", "   ", "\n\n\n", "\r\n \r\n"])
def test_blank_input_has_no_blocks(text: str) -> None:
    assert build_text_document(text).blocks == ()


def test_document_rejects_blocks_that_do_not_match_text() -> None:
    with pytest.raises(ValueError, match="does not match"):
        DocumentIR(
            content_sha256="0" * 64,
            text="abc",
            blocks=(TextBlock(id="b1", text="xyz", offset=0, start_line=1),),
        )


def test_repr_does_not_contain_text() -> None:
    doc = build_text_document("ИИН 900101300123")
    assert "900101300123" not in repr(doc)
    assert "900101300123" not in repr(doc.blocks[0])


@given(st.text(alphabet=st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=300))
def test_blocks_always_slice_the_source_text(text: str) -> None:
    doc = build_text_document(text)
    for block in doc.blocks:
        assert block.text
        assert text[block.offset : block.offset + len(block.text)] == block.text
        assert block.text == block.text.strip()
