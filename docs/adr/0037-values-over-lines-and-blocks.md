# 0037. Values that go on on the next line, whatever is between

Status: accepted, 2026-12-29 (desktop 0.10.2, engine 0.1.11).

## Context

In the first manual test the export of a real 70-page PDF was refused: two organizations
were "still in the output". The export check was right to look and the message was true,
but nothing in the program could replace them, so the person had no way out. The real
document stayed with its owner: what follows was found on invented ones that give the same
message.

* MuPDF parts lines that stand further apart than about 1.5 font sizes. Word's 1.5 spacing
  is 1.72 and double 2.3 to 2.45, so in such a document **every line was a block**. A name
  that goes on on the next line was in no block whole, and the names' model read half
  sentences.
* A heading in two sizes, two cells of a table or a page break part a value too.
* Since 0.10.1 the check reads single line breaks as spaces, over blocks as well. What
  replaces values looked inside blocks only.

On the corpus laid out as PDFs with 1.5 spacing, 0.10.1 left 6 of 226 values in the files
and refused 2 of 8 exports; with single spacing 1 and none. On 96 random layouts it refused
86. Version 0.10.0 did not refuse them: it left the values there and said nothing.

## Decision

**The lines of a paragraph are one block** (`engine/parsers/pdf_paragraphs.py`). Blocks of
MuPDF are joined when the second starts one line below the first in letters of the same
size, and the first is full: the next word had no room on it. Lines centred on one middle
are one heading. An indent, or space wider than the lines' own spacing, starts a paragraph.
Joining too much costs little: with single spacing MuPDF itself puts whole paragraphs
together.

**A value may run over neighbouring blocks**: paragraphs of one flow, cells of one table,
the end of a page and the start of the next (`DocumentIR.follows`). It is found there as a
piece in each block, and each piece knows the full value (`DetectedEntity.whole_text`): they
share its placeholder, its review and its check. Pieces are placed last, where nothing
found inside a block is. Cells of a spreadsheet or a CSV are values of their own.

**Spaces of any kind are one space.** "ТОО «Ромашка»" with a no-break space is the same
value, in the search and in the check.

**The check looks for such places where the source had them.** Two words that stand next to
each other only because what was between them was painted over are not a company's name: the
plan says which values the source has with other spaces or over a line
(`ReplacementPlan.respaced`). A value letter for letter is looked for everywhere, as before,
and now in each of its spellings, not in the first one only.

## Consequences

* The same corpus with 1.5 spacing now gives what it gives with single spacing: 1 of 226
  left (a card number of four digits, `*9921`), no export refused. On 125 random layouts
  with 3 220 values nothing is left and nothing refused.
* The benchmarks and the speed did not change: 70 pages take as long as before.
* `whole_text` is a new field of the API and of both SDKs.
* Not found: a name on two lines in one of two columns that no lines part (the parties'
  signatures side by side): MuPDF gives their lines in turn. The check does not notice it.
  It has to be marked by hand.

## Addition, 2026-12-29: a word cut by a hyphen at the end of a line

Until 0.10.2 such a name was not found again, and the check did not notice it: of
"Берёзова-\nТестова" and "Берё-\nзова" the second line stayed in the file.

A line break right after a hyphen, between two letters or digits, parts nothing. The text
is read both ways: the hyphen is the value's own ("Берёзова-Тестова"), or is there for the
line only ("Берёзова"). A value that stands whole somewhere in the document, or is marked
by hand, is found in both readings, over the pieces a model may have tagged; the check
looks for it in the same way (`text_search.Respaced`).

Not found by itself: a name that stands in the document only once, and is cut there. The
model sees two words. The search in the review finds it (ADR 0039).
