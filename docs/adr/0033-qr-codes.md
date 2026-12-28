# 0033. QR codes on pages and in pictures

Status: accepted, 2026-12-28 (desktop 0.9.0, engine 0.1.8). Pictures inside DOCX and XLSX:
desktop 0.10.0, engine 0.1.9.

## Context

A QR code in a contract or an invoice holds a link, a payment or a contact, often with an
account number, an IIN or a document's number in it. A person cannot read it by eye, and
the engine did not see it: the exported file kept it, and anyone could point a phone at it.

Reading codes needs a library. `zxing-cpp` 3.2.2 (Apache-2.0) is C++ with one Python
module, no dependencies and no network code; its wheel is 0.9 MB. It gets pictures nobody
checked, so a bug in it is a way in.

Measured before deciding, on invented pages (M-series Mac):

* A page is drawn and read in 15 to 35 ms, at 300 and 200 dpi together. Each resolution
  finds codes the other misses. A short link is read from a size of about 8 mm, a long
  text (57 modules a side) from about 10 mm.
* On 60 pages of text, frames and nested squares and 100 pictures of noise no code was
  "read" that was not there.
* The library also reports codes it could not read. On frames most of these are not codes:
  with the check below, 1 of 361 stayed. Of 120 damaged codes 90 were noticed: nearly all
  of those torn, stained or crossed out, and 1 of 30 with a quarter of its dots wrong.
* In a picture, a code is read from 2 pixels a module, slightly blurred and saved as a poor
  JPEG (9 of 10), and from 1 pixel only when it is sharp. Of 90 photographs and pictures
  that come with macOS, up to 16 megapixels, none was taken for a code. One takes 0.24 s on
  average and 0.36 s at most.

## Decision

**Only QR codes: on PDF pages, in PNG and JPEG files, and in the PNG and JPEG pictures of a
DOCX or XLSX.** Hidden layers and stamps are read too. Other codes (Data Matrix, bar codes)
are not, nor pictures in other formats, which are reported as not inspected (ADR 0019).

**The library runs only in a child process** (`engine/code_worker.py`, started by
`core/pipeline/codes.py`) as the probe does (ADR 0023): no network, no environment,
sandboxed where possible, at most 30 s for a page, a minute and a second a page for the
document, 2 GiB. Its answers are checked for sense. When it stops, the engine goes on:
the pages not read are named in a warning that blocks the export (`codes_not_read`,
ADR 0008).

**The version is exact in `pyproject.toml`**, and `uv.lock` holds the checksums. It is
changed only on purpose, after reading what changed.

**What a code says is data.** No link is opened, nothing is logged. It is shown in the
review, as any value.

**A code is a block of the document and a value of the category `QR_CODE`**, on by default:
hidden whole whatever it says, as nobody can judge a code by eye. A person can keep it. With
the category off, what the codes say is read as text, and one with anything to hide in it is
painted over whole.

**A code that was found and cannot be read** is a value too, to be looked at, hidden until
decided. To be told from a frame it must be square, at least 40 pixels, a quarter to three
quarters dark, with dark and light in 22 of its 36 cells.

**On export the place is painted over** with a margin of 4%, as an area a person painted
(ADR 0028): pixels, drawings and text under it go, a black bar is drawn, and the place is
checked. No placeholder is written there, in both modes, and the mapping does not hold the
code: there is nothing in the file to put it back for.

**The codes of the output are read again.** The export fails when a painted code can still
be read, when a code nobody saw turns up, when a kept code holds a value that was hidden
elsewhere, and when a page of the output could not be looked at.

## Pictures inside DOCX and XLSX

They have no pages, so **each PNG or JPEG part is one**, in the order of the package. It is
read once, whatever refers to it, as with OCR (ADR 0019). All go to one child process, one
after another, unpacked one at a time. A document without pictures starts none.

* A code's block comes after the text of its picture and has the picture's part as its
  origin. In a DOCX the window shows it right under the picture.
* The picture itself is painted over and encoded anew; the others only lose their metadata,
  as before. The place is checked in the exported picture, and its codes are read again.
* A picture that cannot be decoded was not looked at: `codes_not_read` blocks the export.
  It says how many pictures, as there is no page to name.
* **An SVG has a PNG beside it.** Word keeps both and shows the SVG. Painting only the PNG
  would leave the code in plain sight, and so it was with any text OCR found there. Now,
  when something is removed from the PNG, the SVG is removed (`images_vector_removed`) and
  the document shows the PNG. An SVG without a PNG is counted as not inspected; ADR 0019
  said so, but it was not done.

## Found on the way: hidden layers were never read

A test with a code in a hidden layer failed, and so did plain text there. Since Phase 2 the
engine switched all layers on before reading (`set_layer`), but MuPDF decides what is shown
when it opens a file, and the switch changed nothing. **Text in a hidden layer of a PDF was
neither found nor removed nor checked, while the warning `pdf_layers` said it was.** The
fixture had no layers, so no test noticed.

Now a file with layers is opened again without its list of layers (`open_shown`), so that
everything in them is plain content, and the list is put back on export. Having all layers
on would not be enough: content can be shown only while a layer is off.
`tests/documents/test_pdf_layers.py` covers each such case.

## Consequences

* Very small, blurred or badly damaged codes can be missed. The pages must still be looked
  through; an area painted by hand hides what was missed.
* A PDF or an image takes about 0.3 s more to open, and as much to export, plus 15 to 35 ms
  for each page: 1.3 s for 70 pages. A DOCX or XLSX with pictures takes 0.3 s more, and
  about 0.2 s for each large picture.
* Word can keep the original of a picture it has applied an effect to, as an HD Photo. That
  is not read, only reported as not inspected.
* A code over the page's own colour gradient cannot be painted clean, and the export is
  refused, as for any area.
* A placeholder for text in a hidden layer is not in that layer: it shows on the page.

## Rejected

* **OpenCV's reader.** Many times the size, and it brings video libraries.
* **Hiding only codes that hold personal data.** The link may be short and lead to it.
* **Opening the link to see what is there.** It would tell the site about the document.
* **Reading codes in the engine's own process.** A crash in the library would stop it.
