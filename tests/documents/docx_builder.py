"""Synthetic DOCX files with known personal data in every place Word can hide it."""

from __future__ import annotations

import io
import zipfile

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Pt

from engine.recognizers.kazakh.iin import iin_check_digit

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def valid_iin(first11: str) -> str:
    return first11 + str(iin_check_digit(first11))


IIN = valid_iin("90010130012")  # 900101300126
HIDDEN_IIN = valid_iin("95010130012")
EMAIL = "a.kim@gmail.com"
LINK_EMAIL = "erlan@mail.kz"
AUTHOR = "Ivan Ivanov"

# Values that must not survive anonymization anywhere in the package.
SECRETS = (
    "Иван",
    "Иванов",
    IIN,
    HIDDEN_IIN,
    EMAIL,
    LINK_EMAIL,
    "Сапарова",
    "Омаров",
    AUTHOR,
    "Петров",
    "8 701 123 45 67",
    "+7 701 555 44 33",
)


def paragraph(xml: str) -> object:
    vml = 'xmlns:v="urn:schemas-microsoft-com:vml"'
    return parse_xml(f"<w:p {nsdecls('w', 'r')} {vml}>{xml}</w:p>")


def build_docx(embedded_object: bool = False, company: bool = True) -> bytes:
    """python-docx's default template already has a thumbnail (docProps/thumbnail.jpeg)."""
    document = docx.Document()

    # A name split over three runs with different formatting.
    p = document.add_paragraph("Договор с ")
    p.add_run("Иван").bold = True
    p.add_run("ов Иван").italic = True
    p.add_run(f" Иванович, ИИН {IIN}.").font.size = Pt(11)

    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "ФИО"
    table.cell(0, 1).text = "Телефон"
    table.cell(1, 0).text = "Сапарова Айгерим"
    table.cell(1, 1).text = "+7 701 555 44 33"
    caption = parse_xml(f'<w:tblCaption {nsdecls("w")} w:val="Контакты: Петров"/>')
    table._tbl.tblPr.append(caption)

    section = document.sections[0]
    section.header.paragraphs[0].text = f"Исполнитель: {EMAIL}"
    section.footer.paragraphs[0].text = f"ИИН {IIN}"

    commented = document.add_paragraph("См. комментарий.")
    document.add_comment(
        commented.runs, text="Позвонить Петрову П.П.", author=AUTHOR, initials="II"
    )

    body = document.element.body
    sect = body[-1]
    raw = [
        # Tracked change: deleted and inserted names.
        '<w:r><w:t xml:space="preserve">Ответственный: </w:t></w:r>'
        f'<w:del w:id="91" w:author="{AUTHOR}" w:date="2026-01-01T00:00:00Z">'
        "<w:r><w:delText>Сапарова Айгерим</w:delText></w:r></w:del>"
        f'<w:ins w:id="92" w:author="{AUTHOR}" w:date="2026-01-01T00:00:00Z">'
        "<w:r><w:t>Омаров Тимур</w:t></w:r></w:ins>",
        # A field code with an e-mail address, and its displayed text.
        f'<w:fldSimple w:instr=" HYPERLINK &quot;mailto:{LINK_EMAIL}&quot; ">'
        "<w:r><w:t>написать</w:t></w:r></w:fldSimple>",
        # A VML text box.
        '<w:r><w:pict><v:shape id="tb1" style="width:100pt;height:50pt"><v:textbox>'
        "<w:txbxContent><w:p><w:r><w:t>Тел. 8 701 123 45 67</w:t></w:r></w:p>"
        "</w:txbxContent></v:textbox></v:shape></w:pict></w:r>",
        # Hidden text.
        f"<w:r><w:rPr><w:vanish/></w:rPr><w:t>Скрыто: ИИН {HIDDEN_IIN}</w:t></w:r>",
    ]
    for xml in raw:
        sect.addprevious(paragraph(xml))

    core = document.core_properties
    core.author = AUTHOR
    core.last_modified_by = AUTHOR
    core.title = "Договор с Ивановым И.И."
    core.comments = f"Контакт: {EMAIL}"

    buffer = io.BytesIO()
    document.save(buffer)
    data = buffer.getvalue()
    data = _with_external_link(data)
    if company:
        data = _patch(
            data,
            "docProps/app.xml",
            lambda xml: xml.replace(
                "</Properties>",
                "<Company>ТОО Иванов и партнёры</Company><Manager>Иванов Иван</Manager>"
                "</Properties>",
            ),
        )
    if embedded_object:
        data = _with_part(
            data,
            "word/embeddings/oleObject1.bin",
            b"\xd0\xcf\x11\xe0binary",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject",
            "word/_rels/document.xml.rels",
            "embeddings/oleObject1.bin",
            content_type="application/vnd.openxmlformats-officedocument.oleObject",
        )
    return data


def _with_external_link(data: bytes) -> bytes:
    rel = (
        '<Relationship Id="rIdMail" Type="http://schemas.openxmlformats.org/officeDocument/'
        f'2006/relationships/hyperlink" Target="mailto:{LINK_EMAIL}" TargetMode="External"/>'
    )
    return _patch(
        data,
        "word/_rels/document.xml.rels",
        lambda xml: xml.replace("</Relationships>", rel + "</Relationships>"),
    )


def _with_part(
    data: bytes,
    name: str,
    content: bytes,
    rel_type: str,
    rels_part: str,
    target: str,
    content_type: str | None = None,
) -> bytes:
    rel = f'<Relationship Id="rIdX{len(name)}" Type="{rel_type}" Target="{target}"/>'
    data = _patch(
        data, rels_part, lambda xml: xml.replace("</Relationships>", rel + "</Relationships>")
    )
    if content_type:
        override = f'<Override PartName="/{name}" ContentType="{content_type}"/>'
        data = _patch(
            data, "[Content_Types].xml", lambda xml: xml.replace("</Types>", override + "</Types>")
        )
    elif name.endswith(".jpeg"):
        default = '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        data = _patch(
            data,
            "[Content_Types].xml",
            lambda xml: (
                xml
                if 'Extension="jpeg"' in xml
                else xml.replace("<Default ", default + "<Default ", 1)
            ),
        )
    return _add(data, name, content)


def _patch(data: bytes, name: str, change: object) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            content = source.read(info)
            if info.filename == name:
                content = change(content.decode("utf-8")).encode("utf-8")  # type: ignore[operator]
            target.writestr(info, content)
    return output.getvalue()


def _add(data: bytes, name: str, content: bytes) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        target.writestr(name, content)
    return output.getvalue()


def parts(data: bytes) -> dict[str, bytes]:
    archive = zipfile.ZipFile(io.BytesIO(data))
    return {info.filename: archive.read(info) for info in archive.infolist()}
