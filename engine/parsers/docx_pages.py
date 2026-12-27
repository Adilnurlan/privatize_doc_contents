"""About which page of a DOCX a paragraph is on.

A DOCX has no pages: Word lays the text out anew on every computer. But it leaves a mark
where each page began when it last saved the file (``w:lastRenderedPageBreak``), and the
file holds the breaks its author made: page breaks, paragraphs that start a page, sections.
The numbers from them are close to what Word shows, and never exact, so they are kept
apart from the pages of a PDF (``BlockOrigin.about_page``).

Many programs that write DOCX leave no marks. Then only the breaks are known, and they are
used only when no "page" between them is longer than a page can be.
"""

from __future__ import annotations

from collections import Counter

from lxml import etree

__all__ = ["pages_of"]

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

_P, _TBL, _TR, _TC, _PPR = (f"{_W}{tag}" for tag in ("p", "tbl", "tr", "tc", "pPr"))
_SECTION = f"{_W}sectPr"
# Pictures and shapes; the paragraphs of a text box are on the page of the one that holds it.
_OBJECTS = {f"{_W}drawing", f"{_W}pict", f"{_W}object", f"{_MC}AlternateContent"}
_GONE = {f"{_W}del", f"{_W}moveFrom"}  # tracked deletions take no room
_SAME_PAGE = {"continuous", "nextColumn"}  # sections that start where the last one ended
_FULL_PAGE = 8000  # characters: more than a page of small print


def pages_of(root: etree._Element) -> dict[etree._Element, int]:
    """The page of every paragraph of the main document part; empty when it is not known,
    or when there is only one."""
    body = root.find(f"{_W}body")
    if body is None:
        return {}
    reader = _Reader(root)
    reader.read(body)
    longest = max(reader.lengths.values(), default=0)
    if max(reader.pages.values(), default=1) == 1:
        return {}
    if not reader.marked and longest > _FULL_PAGE:
        return {}
    return reader.pages


class _Reader:
    def __init__(self, root: etree._Element) -> None:
        self.pages: dict[etree._Element, int] = {}
        self.lengths: Counter[int] = Counter()  # characters by page
        self.marked = False  # Word left marks
        self._page = 1
        # Right after a break: the mark Word leaves behind it is about the same break.
        self._broken = False
        self._seen: int | None = None  # the page of the first text read since it was cleared
        kinds = [
            kind.get(f"{_W}val", "") if (kind := s.find(f"{_W}type")) is not None else ""
            for s in root.iter(_SECTION)
            if (parent := s.getparent()) is not None and parent.tag in (_PPR, f"{_W}body")
        ]
        # How the next section starts is written in the next section.
        self._next_sections = iter(kinds[1:])

    def read(self, parent: etree._Element) -> None:
        for child in parent:
            if child.tag == _P:
                self._paragraph(child)
            elif child.tag == _TR:
                self._row(child)
            elif isinstance(child.tag, str):  # tables, cells, content controls
                self.read(child)

    def _break(self) -> None:
        self._page += 1
        self._broken = True

    def _mark(self) -> None:
        self.marked = True
        if not self._broken:
            self._page += 1
        self._broken = False

    def _paragraph(self, paragraph: etree._Element) -> None:
        properties = paragraph.find(_PPR)
        if properties is not None and self.pages and not self._broken:
            starts = properties.find(f"{_W}pageBreakBefore")
            if starts is not None and starts.get(f"{_W}val", "1") not in ("0", "false", "off"):
                self._break()
        page: int | None = None  # where its text begins
        self.pages[paragraph] = self._page
        stack = list(reversed(paragraph))
        while stack:
            element = stack.pop()
            tag = element.tag
            if tag == f"{_W}lastRenderedPageBreak":
                self._mark()
            elif tag == f"{_W}br" and element.get(f"{_W}type") == "page":
                self._break()
            elif tag == f"{_W}t":
                if text := (element.text or "").strip():
                    page = page or self._page
                    self._seen = self._seen or self._page
                    self.lengths[self._page] += len(text)
                    self._broken = False
            elif tag in _OBJECTS:
                self._broken = False
                self.pages.update((p, self._page) for p in element.iter(_P))
            elif tag != _PPR and tag not in _GONE:
                stack.extend(reversed(element))
        if page is not None:
            self.pages[paragraph] = page
        ends = properties is not None and properties.find(_SECTION) is not None
        if ends and next(self._next_sections, "continuous") not in _SAME_PAGE:
            self._break()

    def _row(self, row: etree._Element) -> None:
        """A row is shown whole, on the page where its text begins. Every cell that goes on
        over a page has its own mark, so the cells are read side by side."""
        start, broken, seen = self._page, self._broken, self._seen
        begins: int | None = None
        end = start
        stack = list(reversed(row))
        while stack:
            cell = stack.pop()
            if cell.tag != _TC:
                stack.extend(reversed(cell))
                continue
            self._page, self._seen = begins or start, None
            # A mark before the text of a later cell is about the row's own page.
            self._broken = broken if begins is None else True
            self.read(cell)
            begins = begins or self._seen
            end = max(end, self._page)
        self._page, self._seen = end, seen or begins
        self._broken = broken and begins is None
        page = begins or start
        self.pages.update((p, page) for p in row.iter(_P))
