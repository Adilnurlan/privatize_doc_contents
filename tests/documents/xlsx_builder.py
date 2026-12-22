"""Synthetic XLSX files with known personal data in every place Excel can hide it.

openpyxl writes the base workbook; the XML is then patched for what openpyxl does not
write: cached formula results, inline and rich-text strings, threaded comments, a pivot
cache, the saved folder path and the company property.
"""

from __future__ import annotations

import io
import zipfile

import openpyxl
from openpyxl.comments import Comment
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from tests.documents.docx_builder import AUTHOR, EMAIL, HIDDEN_IIN, IIN, LINK_EMAIL

FORMULA_EMAIL = "b.serik@mail.kz"
THREAD_EMAIL = "t.akhmetov@mail.kz"
DEFINED_PHONE = "+7 702 555 66 77"
PHONE = "+7 701 123 45 67"

# Values that must not survive anonymization anywhere in the package.
SECRETS = (
    IIN,
    HIDDEN_IIN,
    EMAIL,
    LINK_EMAIL,
    FORMULA_EMAIL,
    THREAD_EMAIL,
    DEFINED_PHONE,
    PHONE,
    "Сапарова",
    "Омаров",
    "Нурланов",
    "Жумабаева",
    "Петров",
    "Ахметов",
    AUTHOR,
    "ivanov",  # in the saved folder path
    "ТОО Ромашка",
)

X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def build_xlsx(*, embedded_object: bool = False, revisions: bool = False) -> bytes:
    workbook = openpyxl.Workbook()
    workbook.properties.creator = AUTHOR
    workbook.properties.lastModifiedBy = AUTHOR
    workbook.properties.title = "Сотрудники отдела"

    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Сотрудники"
    sheet["A1"] = "Список сотрудников"  # a caption above the real header
    for column, title in enumerate(("ФИО", "ИИН", "Email", "Телефон", "Отдел"), 1):
        sheet.cell(2, column, title)
    sheet["A3"] = "Сапарова Айгерим"
    sheet["B3"] = int(IIN)  # an IIN stored as a number
    sheet["C3"] = EMAIL
    sheet["D3"] = PHONE
    sheet["E3"] = "Бухгалтерия"
    sheet["A4"] = "Омаров Тимур"
    sheet["E4"] = "Бухгалтерия"
    sheet["A5"] = "INLINE"  # becomes an inline string
    sheet["A6"] = "RICH"  # becomes a rich-text shared string split over two runs
    sheet["F3"] = "=A3"
    sheet["G3"] = "=B3"
    sheet["H3"] = f'="Контакт: "&"{FORMULA_EMAIL}"'
    sheet["C3"].hyperlink = f"mailto:{LINK_EMAIL}"
    # Excel and Numbers start a comment with its author's name.
    sheet["A3"].comment = Comment(f"{AUTHOR}:\nПроверить данные у Петрова П.П.", AUTHOR)
    sheet.oddHeader.center.text = "Ответственный: Ахметов Ерлан"
    sheet.oddFooter.right.text = "Стр. &P"
    validation = DataValidation(type="list", formula1='"Сапарова Айгерим,Омаров Тимур"')
    validation.add("A10")
    sheet.add_data_validation(validation)

    hidden = workbook.create_sheet("Архив")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "ИИН"
    hidden["A2"] = HIDDEN_IIN

    workbook.defined_names["contact_phone"] = DefinedName(
        "contact_phone", attr_text=f'"{DEFINED_PHONE}"'
    )

    buffer = io.BytesIO()
    workbook.save(buffer)
    data = buffer.getvalue()

    files = parts(data)
    _share_strings(files, keep_inline=frozenset({"A5"}))
    _patch_sheet(files)
    files["xl/workbook.xml"] = _patch_workbook(files["xl/workbook.xml"].decode())
    app = files["docProps/app.xml"].decode()
    files["docProps/app.xml"] = app.replace(
        "</Properties>", "<Company>ТОО Ромашка</Company></Properties>"
    ).encode()
    _add_threaded_comments(files)
    _add_pivot_cache(files)
    if embedded_object:
        _add_part(
            files,
            "xl/embeddings/oleObject1.bin",
            b"\xd0\xcf\x11\xe0binary",
            "application/vnd.openxmlformats-officedocument.oleObject",
        )
    if revisions:
        _add_part(
            files,
            "xl/revisions/revisionHeaders.xml",
            f'<?xml version="1.0"?><headers xmlns="{X}" '
            'guid="{00000000-0000-0000-0000-000000000001}"/>'.encode(),
            f"{_CT}.revisionHeaders+xml",
        )
    return zip_of(files)


def _share_strings(files: dict[str, bytes], keep_inline: frozenset[str] = frozenset()) -> None:
    """Move inline strings into a shared-string table, as Excel saves them."""
    from lxml import etree

    table: list[str] = []
    for name in [n for n in files if n.startswith("xl/worksheets/sheet")]:
        root = etree.fromstring(files[name])
        for cell in root.iter(f"{{{X}}}c"):
            inline = cell.find(f"{{{X}}}is")
            if cell.get("t") != "inlineStr" or inline is None or cell.get("r") in keep_inline:
                continue
            text = "".join(inline.itertext())
            if text not in table:
                table.append(text)
            cell.remove(inline)
            cell.set("t", "s")
            etree.SubElement(cell, f"{{{X}}}v").text = str(table.index(text))
        files[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    items = "".join(f"<si><t>{_escape(t)}</t></si>" for t in table)
    _add_part(
        files,
        "xl/sharedStrings.xml",
        f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{X}" count="{len(table)}" '
        f'uniqueCount="{len(table)}">{items}</sst>'.encode(),
        f"{_CT}.sharedStrings+xml",
    )
    rels = files["xl/_rels/workbook.xml.rels"].decode()
    files["xl/_rels/workbook.xml.rels"] = rels.replace(
        "</Relationships>",
        '<Relationship Id="rIdSst" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
    ).encode()


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _patch_sheet(files: dict[str, bytes]) -> None:
    from lxml import etree

    root = etree.fromstring(files["xl/worksheets/sheet1.xml"])
    cells = {c.get("r"): c for c in root.iter(f"{{{X}}}c")}
    cells["A5"].find(f"{{{X}}}is/{{{X}}}t").text = "Нурланов Данияр"  # type: ignore[union-attr]
    # Cached results of formulas, as Excel saves them.
    for reference, cached, text_result in (
        ("F3", "Сапарова Айгерим", True),
        ("G3", IIN, False),
        ("H3", f"Контакт: {FORMULA_EMAIL}", True),
    ):
        cell = cells[reference]
        cell.find(f"{{{X}}}v").text = cached  # type: ignore[union-attr]
        if text_result:
            cell.set("t", "str")
    files["xl/worksheets/sheet1.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    # A shared string in rich text: a name split over a bold and a plain run.
    sst = files["xl/sharedStrings.xml"].decode()
    assert "<si><t>RICH</t></si>" in sst
    files["xl/sharedStrings.xml"] = sst.replace(
        "<si><t>RICH</t></si>",
        '<si><r><rPr><b/></rPr><t xml:space="preserve">Жумабаева </t></r><r><t>Сауле</t></r></si>',
    ).encode()


def _patch_workbook(xml: str) -> str:
    path = (
        '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        '<mc:Choice Requires="x15"><x15ac:absPath url="C:\\Users\\ivanov\\Documents\\" '
        'xmlns:x15ac="http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac"/>'
        "</mc:Choice></mc:AlternateContent>"
    )
    head, rest = xml.split("<workbookPr", 1)
    return head + path + "<workbookPr" + rest


def _add_threaded_comments(files: dict[str, bytes]) -> None:
    tc = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"
    person_id = "{11111111-1111-1111-1111-111111111111}"
    _add_part(
        files,
        "xl/threadedComments/threadedComment1.xml",
        (
            f'<?xml version="1.0"?><ThreadedComments xmlns="{tc}">'
            f'<threadedComment ref="D3" dT="2026-01-01T00:00:00.00" personId="{person_id}" '
            'id="{22222222-2222-2222-2222-222222222222}">'
            f"<text>Написать на {THREAD_EMAIL}</text></threadedComment></ThreadedComments>"
        ).encode(),
        "application/vnd.ms-excel.threadedcomments+xml",
    )
    _add_part(
        files,
        "xl/persons/person.xml",
        (
            f'<?xml version="1.0"?><personList xmlns="{tc}" xmlns:x="{X}">'
            f'<person displayName="{AUTHOR}" id="{person_id}" userId="ivanov@corp.kz" '
            'providerId="AD"/></personList>'
        ).encode(),
        "application/vnd.ms-excel.person+xml",
    )


def _add_pivot_cache(files: dict[str, bytes]) -> None:
    _add_part(
        files,
        "xl/pivotCache/pivotCacheDefinition1.xml",
        (
            f'<?xml version="1.0"?><pivotCacheDefinition xmlns="{X}" recordCount="2">'
            '<cacheSource type="worksheet"><worksheetSource ref="A2:A4" sheet="Сотрудники"/>'
            '</cacheSource><cacheFields count="1"><cacheField name="ФИО" numFmtId="0">'
            '<sharedItems count="2"><s v="Сапарова Айгерим"/><s v="Омаров Тимур"/>'
            "</sharedItems></cacheField></cacheFields></pivotCacheDefinition>"
        ).encode(),
        f"{_CT}.pivotCacheDefinition+xml",
    )


def _add_part(files: dict[str, bytes], name: str, content: bytes, content_type: str) -> None:
    files[name] = content
    types = files["[Content_Types].xml"].decode()
    types = types.replace(
        "</Types>", f'<Override PartName="/{name}" ContentType="{content_type}"/></Types>'
    )
    files["[Content_Types].xml"] = types.encode()


def parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def zip_of(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def workbook_with(cells: dict[str, object]) -> bytes:
    """A one-sheet workbook with the given cell values and a shared-string table."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    for reference, value in cells.items():
        sheet[reference] = value
    buffer = io.BytesIO()
    workbook.save(buffer)
    files = parts(buffer.getvalue())
    _share_strings(files)
    return zip_of(files)
