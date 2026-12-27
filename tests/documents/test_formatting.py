"""How a DOCX or XLSX looks, as the review shows it (ADR 0032)."""

from __future__ import annotations

import io
from typing import Any

import docx
import openpyxl
import pymupdf
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.shared import Cm, Pt
from openpyxl.styles import Alignment, Font, PatternFill

from engine.core.document_ir.formatting import BlockFormat, Formatting
from engine.core.pipeline.documents import LoadedDocument, load_document
from engine.parsers.base import SourceFile
from engine.parsers.docx_format import _written
from engine.parsers.ooxml.package import OoxmlPackage

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _looks(document: Any, name: str = "a.docx") -> tuple[LoadedDocument, Formatting]:
    buffer = io.BytesIO()
    document.save(buffer)
    loaded = load_document(SourceFile(name, buffer.getvalue()))
    assert loaded.handler.formatting is not None
    return loaded, loaded.handler.formatting(loaded.source)


def _by_text(loaded: LoadedDocument, formatting: Formatting) -> dict[str, BlockFormat]:
    return {
        b.text: formatting.blocks[b.id] for b in loaded.document.blocks if b.id in formatting.blocks
    }


def _png(width: int = 60, height: int = 30) -> bytes:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), 0)
    pixmap.clear_with(200)
    return bytes(pixmap.tobytes("png"))


# --- text ----------------------------------------------------------------------------


def test_headings_alignment_and_indents() -> None:
    document = docx.Document()
    document.add_heading("Title", 0)
    document.add_heading("Section", 2)
    document.add_paragraph("middle").alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph("both").alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    document.add_paragraph("in").paragraph_format.left_indent = Cm(2.54)
    document.add_paragraph("plain")
    looks = _by_text(*_looks(document))
    assert (looks["Title"].heading, looks["Section"].heading) == (1, 2)
    assert looks["Section"].spans[0].bold  # said by the style, not by the run
    assert (looks["middle"].align, looks["both"].align) == ("center", "justify")
    assert looks["in"].indent == pytest.approx(72, abs=0.1)
    assert "plain" not in looks


def test_bold_and_the_like_by_characters() -> None:
    document = docx.Document()
    style = document.styles.add_style("Loud", 1)
    style.font.bold = True
    style.base_style = document.styles["Normal"]
    paragraph = document.add_paragraph()
    paragraph.add_run("one ")
    paragraph.add_run("two").bold = True
    paragraph.add_run(" three").bold = True
    paragraph.add_run(" four").italic = True
    run = paragraph.add_run(" five")
    run.underline = run.font.strike = True
    loud = document.add_paragraph("loud ", style="Loud")
    loud.add_run("quiet").bold = False
    looks = _by_text(*_looks(document))
    spans = [
        (s.start, s.end, s.bold, s.italic, s.underline, s.strike)
        for s in looks["one two three four five"].spans
    ]
    assert spans == [
        (4, 13, True, False, False, False),  # two runs that look the same
        (13, 18, False, True, False, False),
        (18, 23, False, False, True, True),
    ]
    assert [(s.start, s.end) for s in looks["loud quiet"].spans] == [(0, 5)]


def test_styles_based_on_each_other_in_a_circle() -> None:
    document = docx.Document()
    for name, base in (("A", "B"), ("B", "A")):
        document.styles.element.append(
            parse_xml(
                f'<w:style {_W} w:type="paragraph" w:styleId="{name}"><w:name w:val="{name}"/>'
                f'<w:basedOn w:val="{base}"/><w:rPr><w:b/></w:rPr></w:style>'
            )
        )
    document.add_paragraph("round")._p.get_or_add_pPr().append(
        parse_xml(f'<w:pStyle {_W} w:val="A"/>')
    )
    assert _by_text(*_looks(document))["round"].spans[0].bold


# --- lists ---------------------------------------------------------------------------


def _level(at: int, text: str, style: str = "decimal", start: int = 1, more: str = "") -> str:
    return (
        f'<w:lvl w:ilvl="{at}"><w:start w:val="{start}"/><w:numFmt w:val="{style}"/>{more}'
        f'<w:lvlText w:val="{text}"/><w:pPr><w:ind w:left="{720 * (at + 1)}"/></w:pPr></w:lvl>'
    )


def _numbered(items: list[tuple[str, int, int]], definitions: str) -> dict[str, BlockFormat]:
    """``items``: text, list, level."""
    document = docx.Document()
    numbering = document.part.numbering_part.element
    for child in list(numbering):
        numbering.remove(child)
    for child in parse_xml(f"<w:numbering {_W}>{definitions}</w:numbering>"):
        numbering.append(child)
    for text, number, level in items:
        document.add_paragraph(text)._p.get_or_add_pPr().append(
            parse_xml(
                f'<w:numPr {_W}><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>'
            )
        )
    return _by_text(*_looks(document))


def test_lists_are_numbered_as_word_does() -> None:
    contract = _level(0, "%1.") + _level(1, "%1.%2.") + _level(2, "%3)", "russianLower")
    looks = _numbered(
        [
            ("a", 1, 0), ("b", 1, 1), ("c", 1, 1), ("d", 1, 2), ("", 1, 2), ("f", 1, 2),
            ("g", 1, 0), ("h", 1, 1),
            ("i", 2, 0),  # another list with the same numbers goes on with them …
            ("j", 3, 0),  # … unless it is told to start again
            ("k", 0, 0),
            ("l", 9, 0),  # not defined
        ],
        f'<w:abstractNum w:abstractNumId="5">{contract}</w:abstractNum>'
        '<w:num w:numId="1"><w:abstractNumId w:val="5"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="5"/></w:num>'
        '<w:num w:numId="3"><w:abstractNumId w:val="5"/>'
        '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>',
    )  # fmt: skip
    assert {text: look.label for text, look in looks.items()} == {
        "a": "1.", "b": "1.1.", "c": "1.2.", "d": "а)", "f": "в)",
        "g": "2.", "h": "2.1.", "i": "3.", "j": "1.",
    }  # fmt: skip
    assert looks["b"].indent == 72


def test_bullets_and_legal_numbers() -> None:
    looks = _numbered(
        [("dot", 1, 0), ("dash", 1, 1), ("roman", 2, 0), ("legal", 2, 1), ("none", 3, 0)],
        '<w:abstractNum w:abstractNumId="1">'
        + _level(0, "\uf0b7", "bullet") + _level(1, "–", "bullet") + "</w:abstractNum>"
        + '<w:abstractNum w:abstractNumId="2">'
        + _level(0, "Part %1", "upperRoman", 4) + _level(1, "%1.%2", more="<w:isLgl/>")
        + "</w:abstractNum>"
        + '<w:abstractNum w:abstractNumId="3">' + _level(0, "", "none") + "</w:abstractNum>"
        + "".join(
            f'<w:num w:numId="{n}"><w:abstractNumId w:val="{n}"/></w:num>' for n in (1, 2, 3)
        ),
    )  # fmt: skip
    labels = {text: look.label for text, look in looks.items()}
    assert labels == {"dot": "•", "dash": "–", "roman": "Part IV", "legal": "4.1", "none": None}


@pytest.mark.parametrize(
    ("count", "style", "written"),
    [
        (27, "lowerLetter", "aa"),
        (28, "russianUpper", "Я"),
        (1994, "lowerRoman", "mcmxciv"),
        (7, "decimalZero", "07"),
        (10**6, "upperLetter", "1000000"),  # not a million letters
        (3, "chicago", "3"),
    ],
)
def test_numbers_are_written_in_their_style(count: int, style: str, written: str) -> None:
    assert _written(count, style) == written


# --- pictures ------------------------------------------------------------------------


def test_pictures_have_their_place_in_the_text() -> None:
    document = docx.Document()
    document.add_paragraph("before")
    document.add_picture(io.BytesIO(_png()), width=Pt(144))
    document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph("after")
    table = document.add_table(1, 2)
    table.cell(0, 1).paragraphs[0].add_run().add_picture(io.BytesIO(_png()), width=Pt(30))
    table.cell(0, 0).text = "left"
    loaded, formatting = _looks(document)
    texts = {b.id: b.text for b in loaded.document.blocks}
    first, second = formatting.pictures
    assert first.before is not None
    assert texts[first.before] == "after"
    assert (first.width, first.ratio, first.align, first.shown) == (144, 0.5, "center", True)
    assert first.part is not None
    assert first.part.startswith("word/media/")
    assert (second.origin.row, second.origin.column) == (1, 2)


def test_a_picture_that_cannot_be_drawn_is_told() -> None:
    document = docx.Document()
    document.add_picture(io.BytesIO(_png()))
    buffer = io.BytesIO()
    document.save(buffer)
    package = OoxmlPackage.open(buffer.getvalue())
    [image] = [n for n in package.names if n.startswith("word/media/")]
    data = package.rebuild(set(), replaced={image: b"\x01\x00\x00\x00 not a picture"})
    loaded = load_document(SourceFile("a.docx", data))
    assert loaded.handler.formatting is not None
    [picture] = loaded.handler.formatting(loaded.source).pictures
    assert not picture.shown


# --- cells ---------------------------------------------------------------------------


def test_cells_of_a_workbook() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["Head", 12.5, "text", "2026-01-01"])
    sheet["A1"].font = Font(bold=True, italic=True)
    sheet["A1"].fill = PatternFill("solid", fgColor="FFDDDDDD")
    sheet["A1"].alignment = Alignment(horizontal="center")
    sheet["A2"] = 7
    sheet["A2"].alignment = Alignment(horizontal="left")
    looks = _by_text(*_looks(workbook, "a.xlsx"))
    head = looks["Head"]
    assert (head.align, head.shaded) == ("center", True)
    assert [(s.start, s.end, s.bold, s.italic) for s in head.spans] == [(0, 4, True, True)]
    assert looks["12.5"].align == "right"  # as Excel sets numbers
    assert not {"text", "7", "2026-01-01"} & looks.keys()
