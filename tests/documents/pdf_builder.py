"""Synthetic PDF files with known personal data in every place a PDF can hide it."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pymupdf

from tests.documents.docx_builder import AUTHOR, EMAIL, HIDDEN_IIN, IIN, LINK_EMAIL

PHONE = "+7 701 123 45 67"
FIELD_PHONE = "+7 702 555 66 77"
OLD_TITLE = "Черновик для Сапаровой"

# Values that must not survive anonymization anywhere in the file.
SECRETS = (
    "Иванов",
    IIN,
    HIDDEN_IIN,
    EMAIL,
    LINK_EMAIL,
    PHONE,
    FIELD_PHONE,
    "Петров",
    "Омаров",
    "Сапаров",
    AUTHOR,
)

BODY = (
    "<p style='font-size:11pt;line-height:1.1'>"
    f"Договор с Иванов Иван Иванович, ИИН {IIN}.<br>"
    f"Почта {EMAIL}, телефон {PHONE}, плотная строка<br>"
    "Следующая строка под ней остаётся целиком."
    "</p>"
)


def build_pdf(
    *,
    embedded_file: bool = False,
    scanned_page: bool = False,
    javascript: bool = False,
    garbled: bool = False,
) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_htmlbox(pymupdf.Rect(72, 72, 520, 200), BODY)
    # An OCR-like invisible text layer.
    page.insert_text((72, 250), f"IIN {HIDDEN_IIN}", fontname="helv", render_mode=3)
    page.insert_link(
        {
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(72, 260, 200, 275),
            "uri": f"mailto:{LINK_EMAIL}",
        }
    )
    note = page.add_text_annot((400, 300), "Позвонить Петрову П.П.")
    note.set_info(title=AUTHOR)
    note.update()
    widget = pymupdf.Widget()
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "phone"
    widget.field_value = FIELD_PHONE
    widget.rect = pymupdf.Rect(72, 320, 300, 340)
    page.add_widget(widget)

    rotated = document.new_page()
    rotated.insert_htmlbox(pymupdf.Rect(72, 72, 400, 120), "<p>Исполнитель: Омаров Тимур</p>")
    rotated.set_rotation(90)

    if scanned_page:
        scan = document.new_page()
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 200), 0)
        pixmap.clear_with(200)
        scan.insert_image(scan.rect, pixmap=pixmap)
    if garbled:
        page_garbled = document.new_page()
        for line in range(3):
            page_garbled.insert_text(
                (72, 100 + 14 * line),
                "Договор с Ивановым Иваном Ивановичем",
                fontname="tiro",
                encoding=pymupdf.TEXT_ENCODING_CYRILLIC,
            )
    if embedded_file:
        document.embfile_add("passport.txt", b"secret", filename="passport.txt")
    if javascript:
        xref = document.get_new_xref()
        document.update_object(xref, "<< /S /JavaScript /JS (app.alert\\(1\\)) >>")
        document.xref_set_key(document.pdf_catalog(), "OpenAction", f"{xref} 0 R")

    alt = document.get_new_xref()
    document.update_object(
        alt, f"<< /Type /StructElem /S /Figure /Alt {pymupdf.get_pdf_str('Фото: Петров')} >>"
    )
    document.set_toc([[1, "Договор с Ивановым", 1], [2, "Приложение для Омарова", 2]])
    document.set_metadata(
        {
            "title": OLD_TITLE,
            "author": AUTHOR,
            "subject": "Договор",
            "creator": "Microsoft Word - Иванов_договор.docx",
            "producer": "test",
        }
    )
    document.set_xml_metadata(
        f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        f'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
        f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>{AUTHOR}</dc:creator>'
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
    )
    first = document.tobytes()
    document.close()

    # An incremental update: the old title stays in the file's earlier revision.
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "draft.pdf"
        path.write_bytes(first)
        updated = pymupdf.open(path)
        metadata = dict(updated.metadata or {})
        metadata["title"] = "Договор с Ивановым И.И."
        updated.set_metadata(metadata)
        updated.save(path, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        updated.close()
        data = path.read_bytes()
    assert data.count(b"%%EOF") == 2
    return data


def everything(data: bytes) -> str:
    """All text a PDF holds: page text, values, object dictionaries, decoded streams,
    and the raw bytes. UTF-16 strings are decoded wherever they are."""
    document = pymupdf.open(stream=data, filetype="pdf")
    raw = data.decode("latin-1")
    texts = [raw]
    # UTF-16 strings written as hex, also in objects of earlier revisions.
    for match in re.finditer(r"<FEFF((?:[0-9A-Fa-f]{4})+)>", raw, re.IGNORECASE):
        texts.append(bytes.fromhex(match.group(1)).decode("utf-16-be", "replace"))
    for page in document:
        texts.append(page.get_text())
        for annotation in page.annots() or []:
            texts.extend(str(v) for v in annotation.info.values())
        for widget in page.widgets() or []:
            texts.append(str(widget.field_value))
        texts.extend(str(link.get("uri")) for link in page.get_links())
    texts.extend(str(entry[1]) for entry in document.get_toc())
    texts.extend(str(v) for v in (document.metadata or {}).values())
    texts.append(document.get_xml_metadata() or "")
    for xref in range(1, document.xref_length()):
        texts.append(document.xref_object(xref))
        for key in document.xref_get_keys(xref):
            kind, value = document.xref_get_key(xref, key)
            if kind == "string":
                texts.append(value)
        if document.xref_is_stream(xref):
            stream = document.xref_stream(xref) or b""
            texts.append(stream.decode("latin-1"))
    document.close()
    return "\n".join(texts)
