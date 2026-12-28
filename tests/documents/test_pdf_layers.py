"""Layers of a PDF: what a hidden one holds is found, removed and checked as the rest."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pymupdf
import pytest

from engine.core.anonymization.models import AnonymizationMode
from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.layout import PageArea
from engine.core.pipeline.documents import LoadedDocument, export_document, plan_export
from engine.core.pipeline.render import PageRenderer
from engine.core.pipeline.review import add_manual_entity
from engine.exporters.pdf import failed_pdf_areas
from engine.parsers.base import SourceFile
from tests.documents.test_areas import loaded_pdf
from tests.pipeline.test_page_after import exported, picture, same

# Where each piece of text is shown only in some state of the layers.
HIDDEN = ("Falcon off", "Falcon alloff", "Falcon anyoff", "Falcon usage")
SHOWN = ("Falcon plain", "Falcon on", "Falcon expression")
AREA = PageArea(page=1, x=0.1, y=0.2, width=0.4, height=0.2)


def layered(**how: Any) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    off, on, usage = (document.add_ocg(name, on=name != "off") for name in ("off", "on", "usage"))
    states = "<</View<</ViewState/OFF>>/Export<</ExportState/OFF>>>>"
    document.xref_set_key(usage, "Usage", states)
    document.xref_set_key(
        document.pdf_catalog(),
        "OCProperties/D/AS",
        f"[<</Event/View/OCGs[{usage} 0 R]/Category[/View]>>"
        f"<</Event/Export/OCGs[{usage} 0 R]/Category[/Export]>>]",
    )
    layers = {
        "Falcon plain": 0,
        "Falcon off": off,
        "Falcon on": on,
        "Falcon usage": usage,
        "Falcon alloff": document.set_ocmd(ocgs=[on], policy="AllOff"),
        "Falcon anyoff": document.set_ocmd(ocgs=[on], policy="AnyOff"),
        "Falcon expression": document.set_ocmd(ve=["not", off]),
    }
    for number, (text, layer) in enumerate(layers.items()):
        page.insert_text((72, 100 + 30 * number), text, fontsize=14, oc=layer)
    return bytes(document.tobytes(**how))


def shown(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        return str(document[0].get_text())


def everything(data: bytes) -> str:
    """The text whatever the layers, read without the engine."""
    with pymupdf.open(stream=data, filetype="pdf") as document:
        document.xref_set_key(document.pdf_catalog(), "OCProperties", "null")
        return shown(document.tobytes())


def reviewed(loaded: LoadedDocument, *values: str) -> AnalysisResult:
    document = loaded.document
    analysis = AnalysisResult(
        document_id=document.id,
        format=document.format,
        source_sha256=document.source_sha256,
        engine_version="test",
        entity_types=["PERSON"],
    )
    for value in values:
        assert add_manual_entity(document, analysis, value, "PERSON"), value
    return analysis


def test_the_file_is_what_these_tests_need() -> None:
    assert all(text in shown(layered()) for text in SHOWN)
    assert not any(text in shown(layered()) for text in HIDDEN)
    assert all(text in everything(layered()) for text in (*SHOWN, *HIDDEN))


def test_text_of_every_layer_is_read() -> None:
    loaded = loaded_pdf(layered())
    text = "\n".join(b.text for b in loaded.document.blocks)
    assert all(piece in text for piece in (*SHOWN, *HIDDEN))
    assert "pdf_layers" in {w.code for w in loaded.warnings}
    assert "pdf_layers" not in {w.code for w in loaded_pdf(_plain()).warnings}


def _plain() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 100), "Falcon plain")
    return bytes(document.tobytes())


@pytest.mark.parametrize("mode", list(AnonymizationMode))
def test_a_value_goes_from_every_layer(mode: AnonymizationMode) -> None:
    loaded = loaded_pdf(layered())
    outcome = export_document(loaded, reviewed(loaded, "Falcon"), mode)
    assert outcome.report.verification.passed, outcome.report.verification
    assert "Falcon" not in everything(outcome.data)
    assert "pdf_layout_changed" not in {w.code for w in outcome.report.warnings}


def test_layers_keep_their_state() -> None:
    data = layered()
    loaded = loaded_pdf(data)
    output = export_document(loaded, reviewed(loaded, "plain")).data
    with (
        pymupdf.open(stream=data, filetype="pdf") as before,
        pymupdf.open(stream=output, filetype="pdf") as after,
    ):
        names = [{g["name"]: g["on"] for g in d.get_ocgs().values()} for d in (before, after)]
        assert names[0] == names[1] == {"off": False, "on": True, "usage": True}
    for text in ("Falcon on", "Falcon expression"):
        assert text in shown(output)
    for text in HIDDEN:
        assert text not in shown(output)
        assert text in everything(output)


def test_an_owner_password_stays() -> None:
    data = layered(
        encryption=pymupdf.mupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        permissions=pymupdf.mupdf.PDF_PERM_PRINT,
    )
    loaded = loaded_pdf(data)
    assert "Falcon off" in "\n".join(b.text for b in loaded.document.blocks)
    output = export_document(loaded, reviewed(loaded, "Falcon")).data
    with pymupdf.open(stream=output, filetype="pdf") as document:
        assert document.metadata["encryption"]
    assert "Falcon" not in everything(output)


def test_the_check_of_a_painted_area_sees_hidden_layers() -> None:
    document = pymupdf.open()
    page = document.new_page()
    layer = document.add_ocg("off", on=False)
    page.insert_text((80, 200), "hidden under the area", oc=layer)
    page.draw_rect((59.5, 168.4, 297.5, 336.8), color=None, fill=(0, 0, 0))
    source = SourceFile("a.pdf", document.tobytes())
    assert failed_pdf_areas(source, [AREA]) == [1]


def test_an_area_takes_what_hidden_layers_hold_there() -> None:
    loaded = loaded_pdf(layered())
    analysis = reviewed(loaded)
    analysis.areas = [PageArea(page=1, x=0.05, y=0.05, width=0.6, height=0.6)]
    outcome = export_document(loaded, analysis)
    assert outcome.report.verification.passed, outcome.report.verification
    assert "Falcon" not in everything(outcome.data)


def test_the_page_after_hides_what_the_file_hides() -> None:
    loaded = loaded_pdf(layered())
    analysis = reviewed(loaded, "plain")
    output = export_document(loaded, analysis).data
    renderer = PageRenderer(ocr=lambda: None)
    try:
        plan = plan_export(loaded, analysis)
        after = renderer.page(uuid4(), loaded.source, loaded.document, 1, 595, plan)
    finally:
        renderer.close()
    assert same(picture(after), exported(output, 1))
