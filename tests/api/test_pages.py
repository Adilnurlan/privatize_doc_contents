"""Pages of a document over the API: their sizes, where detections are, their pictures,
and areas painted over by hand."""

from __future__ import annotations

import base64
import io
from typing import Any
from uuid import uuid4

import docx
import pymupdf
import pytest

from tests.api.helpers import Api

IIN = "900101300126"
SAME = str(uuid4())


def _pdf(pages: int = 2) -> bytes:
    document = pymupdf.open()
    for number in range(1, pages + 1):
        page = document.new_page()
        page.insert_text((72, 100), f"IIN {IIN} on page {number}", fontsize=12)
        page.draw_circle((400, 700), 30, color=(0, 0, 1), width=3)
    return bytes(document.tobytes())


def _open(api: Api, name: str = "a.pdf", data: bytes | None = None) -> str:
    (api.root / name).write_bytes(data or _pdf())
    accepted = api.post("/analyze", {"path": str(api.root / name)}).json()
    assert api.wait(accepted["job_id"])["status"] == "succeeded"
    return str(accepted["document_id"])


def _area(page: int | None = 1, **changes: Any) -> dict[str, Any]:
    # The circle of _pdf.
    box = {"x": 0.55, "y": 0.75, "width": 0.25, "height": 0.15}
    return {"id": str(uuid4()), "page": page, **box, **changes}


def _picture(
    api: Api, document_id: str, page: int, width: int, after: str | None = None
) -> pymupdf.Pixmap:
    query = f"width={width}" + (f"&after={after}" if after else "")
    response = api.get(f"/documents/{document_id}/pages/{page}?{query}")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["media_type"] == "image/jpeg"
    return pymupdf.Pixmap(base64.b64decode(response.json()["data"]))


def test_the_layout_says_where_detections_are(api: Api) -> None:
    document_id = _open(api)
    response = api.get(f"/documents/{document_id}/layout")
    assert response.headers["cache-control"] == "no-store"
    layout = response.json()
    assert [(round(p["width"]), round(p["height"])) for p in layout["pages"]] == [(595, 842)] * 2
    entities = api.get(f"/documents/{document_id}/entities").json()["entities"]
    [first] = [e for e in entities if e["location"]["page"] == 1]
    [place] = layout["places"][first["id"]]
    assert place["page"] == 1
    assert 72 / 595 < place["x"] < 110 / 595
    assert place["y"] < 100 / 842 < place["y"] + place["height"]


def test_where_pieces_of_the_text_are(api: Api) -> None:
    document_id = _open(api)
    blocks = api.get(f"/documents/{document_id}/blocks").json()["blocks"]
    [second] = [b for b in blocks if "on page 2" in b["text"]]
    start = second["text"].index("page 2")
    spans = [
        {"block_id": second["id"], "start": start, "end": start + 6},
        {"block_id": second["id"], "start": 0, "end": 3},
        {"block_id": second["id"], "start": 5000, "end": 6000},
        {"block_id": "no such block", "start": 0, "end": 3},
    ]
    response = api.post(f"/documents/{document_id}/places", {"spans": spans})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    [[page], [label], beyond, unknown] = response.json()["places"]
    assert (page["page"], label["page"]) == (2, 2)
    assert label["x"] == pytest.approx(72 / 595, abs=0.01)
    assert page["x"] > label["x"] + label["width"]
    assert (beyond, unknown) == ([], [])

    for wrong in (
        [{"block_id": second["id"], "start": -1, "end": 3}],
        [{"block_id": second["id"], "start": 0, "end": 3, "text": "IIN"}],
        [spans[0]] * 2001,
    ):
        response = api.post(f"/documents/{document_id}/places", {"spans": wrong})
        assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_request")
    assert api.post(f"/documents/{uuid4()}/places", {"spans": []}).status_code == 404


def test_text_without_pages_is_nowhere_on_them(api: Api) -> None:
    document_id = _open(api, "a.txt", f"ИИН {IIN}".encode())
    [block] = api.get(f"/documents/{document_id}/blocks").json()["blocks"]
    spans = [{"block_id": block["id"], "start": 0, "end": 3}]
    response = api.post(f"/documents/{document_id}/places", {"spans": spans})
    assert response.json() == {"places": [[]]}


def test_a_picture_of_a_page(api: Api) -> None:
    document_id = _open(api)
    picture = _picture(api, document_id, 2, 300)
    assert (picture.width, picture.height) == (300, 425)
    assert picture.pixel(5, 5)[0] > 250
    assert _picture(api, document_id, 1, 600).width == 600
    for page in (0, 3):
        response = api.get(f"/documents/{document_id}/pages/{page}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "page_not_found"
    assert api.get(f"/documents/{document_id}/pages/1?width=99999").status_code == 422


def test_a_picture_of_the_page_after_follows_the_review(api: Api) -> None:
    document_id = _open(api)
    value, circle = (90, 97), (400, 670)  # on the IIN, on the circle's line

    def dark(after: str) -> list[bool]:
        picture = _picture(api, document_id, 1, 595, after)
        around = [
            min(sum(picture.pixel(x + dx, y + dy)) for dx in range(9) for dy in range(-3, 4))
            for x, y in (value, circle)
        ]
        return [darkest < 30 for darkest in around]

    api.post(f"/documents/{document_id}/areas", {"areas": [_area(1)]})
    assert dark("blackout") == [True, True]
    api.post(f"/documents/{document_id}/areas", {"areas": []})
    assert dark("blackout") == [True, False]
    [first, *_] = api.get(f"/documents/{document_id}/entities").json()["entities"]
    before = _picture(api, document_id, 1, 595).samples
    assert _picture(api, document_id, 1, 595, "placeholder").samples != before
    api.post(
        f"/documents/{document_id}/decisions",
        {"decisions": [{"entity_id": first["id"], "status": "rejected", "scope": "one"}]},
    )
    assert _picture(api, document_id, 1, 595, "placeholder").samples == before
    assert api.get(f"/documents/{document_id}/pages/1?after=other").status_code == 422


def test_painted_areas_go_from_the_export(api: Api) -> None:
    document_id = _open(api)
    assert api.get(f"/documents/{document_id}/areas").json() == {"areas": []}
    areas = [_area(1), _area(None, y=0.05, height=0.05)]
    assert api.post(f"/documents/{document_id}/areas", {"areas": areas}).json() == {"areas": areas}
    assert api.get(f"/documents/{document_id}/areas").json() == {"areas": areas}

    output = api.root / "a.anonymized.pdf"
    accepted = api.post("/redact", {"document_id": document_id, "output_path": str(output)})
    job = api.wait(accepted.json()["job_id"])
    assert (job["status"], job["verified"]) == ("succeeded", True)
    report = api.get(f"/documents/{document_id}/report").json()
    assert report["areas"] == 2
    assert report["verification"]["areas_failed"] == []
    with pymupdf.open(output) as document:
        curves = [sum(i[0] == "c" for d in p.get_drawings() for i in d["items"]) for p in document]
        assert curves[0] == 0
        assert curves[1] > 0

    # Undo is the old list again; the report of the export before is no longer current.
    assert api.post(f"/documents/{document_id}/areas", {"areas": []}).json() == {"areas": []}
    assert api.get(f"/documents/{document_id}/report").status_code == 404


@pytest.mark.parametrize(
    ("areas", "status", "code"),
    [
        ([_area(3)], 404, "page_not_found"),
        ([_area(1, x=0.9)], 422, "invalid_request"),
        ([_area(0)], 422, "invalid_request"),
        ([_area(1, note="x")], 422, "invalid_request"),
        ([_area(1, id=SAME), _area(2, id=SAME)], 400, "duplicate_area"),
    ],
)
def test_areas_are_checked(api: Api, areas: list[dict[str, Any]], status: int, code: str) -> None:
    document_id = _open(api)
    response = api.post(f"/documents/{document_id}/areas", {"areas": areas})
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert api.get(f"/documents/{document_id}/areas").json() == {"areas": []}


def test_a_document_without_pages(api: Api) -> None:
    document_id = api.analyzed()
    assert api.get(f"/documents/{document_id}/layout").json() == {"pages": [], "places": {}}
    assert api.get(f"/documents/{document_id}/pages/1").status_code == 404
    refused = api.post(f"/documents/{document_id}/areas", {"areas": [_area()]})
    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "no_pages")
    assert api.post(f"/documents/{document_id}/areas", {"areas": []}).status_code == 200


def test_how_a_word_file_looks_and_its_pictures(api: Api) -> None:
    document = docx.Document()
    document.add_heading("Contract", 1)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 200), 0)
    pixmap.clear_with(255)
    document.add_picture(io.BytesIO(pixmap.tobytes("png")))
    document.add_paragraph(f"IIN {IIN}")
    buffer = io.BytesIO()
    document.save(buffer)
    document_id = _open(api, "look.docx", buffer.getvalue())
    response = api.get(f"/documents/{document_id}/formatting")
    assert response.headers["cache-control"] == "no-store"
    look = response.json()
    blocks = api.get(f"/documents/{document_id}/blocks").json()["blocks"]
    heading = next(b["id"] for b in blocks if b["text"] == "Contract")
    # What is as usual is left out.
    assert look["blocks"][heading] == {
        "heading": 1,
        "spans": [{"start": 0, "end": 8, "bold": True}],
    }
    [picture] = look["pictures"]
    assert picture["ratio"] == 0.5
    for query in ("", "&after=blackout"):
        got = api.get(f"/documents/{document_id}/pictures/1?width=100{query}")
        assert got.headers["cache-control"] == "no-store"
        drawn = pymupdf.Pixmap(base64.b64decode(got.json()["data"]))
        assert (drawn.width, drawn.height) == (100, 50)
    for number in (0, 2):
        response = api.get(f"/documents/{document_id}/pictures/{number}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "picture_not_found"


def test_a_format_without_looks(api: Api) -> None:
    document_id = _open(api)
    assert api.get(f"/documents/{document_id}/formatting").json() == {}
    assert api.get(f"/documents/{document_id}/pictures/1").status_code == 404
