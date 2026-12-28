# 0019. Text in images: image files and images in DOCX, XLSX and PDF read with OCR

Status: accepted, 2026-12-24 (Phase 4, step 7). Extends 0018.

## Context

After step 6 only scanned PDF pages were read with OCR. Images inside documents were
reported as not inspected, and image files could not be processed at all. A screenshot
of a form pasted into a DOCX, a scanned ID card in an XLSX, or a photographed page in a
PDF next to typed text kept its personal data. Images also carry their own metadata
(EXIF with the place a photo was taken, the camera, XMP, comments). That metadata
survived the export.

## Decision

1. **What is read.**
   - PNG and JPEG files become a format of their own (`image`), detected from the bytes.
   - PNG and JPEG parts of DOCX and XLSX are read (`word/media/…`, `xl/media/…`). Each
     part is read once, whatever refers to it.
   - Image objects on PDF pages that have text are read, each once however many pages
     show it.
   - Images on scanned pages are already read with the whole page (ADR 0018) and are not
     read again.
   - Other image formats are counted and reported as not inspected: EMF, WMF, SVG, GIF,
     TIFF, PDF image masks, and images too large to decode. (SVG was not counted before
     engine 0.1.9, and with a PNG copy beside it is not: ADR 0033.)
   - Without an OCR engine, an image file is a blocking warning (`image_file_not_read`).
     Images inside documents are then reported as not inspected, as before.
2. **Blocks.** Each OCR paragraph of an image is a block of kind `image_text`. Ids:
   - `image#ocr{n}` for an image file;
   - `{part}#ocr{n}` for a DOCX or XLSX part, whose origin is that part;
   - `img{xref}#ocr{n}` for a PDF image, whose origin is the first page that shows it.

   The analyzer, the review and the report treat these blocks like any other text. The
   desktop application labels them "Текст на изображении (OCR)".
3. **The image as shown.**
   - Decoding uses PyMuPDF, which is already a dependency, and numpy. No Pillow.
   - The EXIF orientation is applied: PyMuPDF ignores it, a viewer does not.
   - Transparent parts are read on white. In a PDF, the soft mask is read with the image.
   - CMYK becomes RGB.
   - PDF images are read at their own resolution, not at the page's.
   - Icons and rules are counted but not read (`images_too_small`): shorter than 16 px on
     a side, or shorter than 50 px on both.
   - Images over 35 megapixels are read at half resolution. An image file over 200
     megapixels is refused, and a PDF image over 100 megapixels is not inspected.
4. **Removal.**
   - Each line of a found value is cut out of the pixels. The cut is grown by 20 % of the
     line height and over punctuation stuck to the value, as for scans.
   - Placeholder mode fills the cut white and draws the placeholder in it, in Helvetica.
     A placeholder outside Latin-1 cannot be drawn: the area stays blank and the export
     warns (`image_replacement_not_drawn`). A placeholder that has to be very small to
     fit also gets a warning (`image_placeholder_small`).
   - Blackout fills the cut black.
   - Transparent cut areas become opaque, so the value cannot show through.
   - DOCX and XLSX: the part is replaced.
   - PDF: the image object itself is rewritten, so the text around it is untouched and
     every page that shows the image changes. This happens *before* the page redaction.
     That redaction blanks image pixels under removed page text (an OCR layer over a
     photo), and writing the image afterwards would bring those pixels back. A test
     checks this order.
5. **Encoding.**
   - A changed image is encoded again from its pixels: PNG, or JPEG at quality 95 if it
     was a JPEG.
   - A changed PDF image is stored as 8-bit grey or RGB, Flate (DCT if it was a JPEG),
     with a new soft mask if it has transparency. The keys of the old encoding are
     removed: decode arrays, colour-key masks, alternates and XMP.
6. **Metadata.** Every PNG and JPEG of an image file, DOCX or XLSX is written without
   metadata (`images_metadata_removed`):
   - an unchanged image loses, losslessly, the PNG `tEXt`, `zTXt`, `iTXt`, `eXIf` and
     `tIME` chunks and the JPEG APP1 (EXIF, XMP), APP12, APP13 (IPTC) and comment
     segments;
   - JFIF, the colour profile and Adobe's colour transform stay, because the image needs
     them to look the same;
   - an image with an EXIF orientation is encoded again upright, because the orientation
     goes with EXIF.

   In a PDF, images lose their XMP, and a JPEG stream loses its metadata segments without
   being encoded again. (PDF viewers ignore EXIF orientation, so nothing is rotated.)
7. **Unsure words are read again.** On a small screenshot, Tesseract read an e-mail
   address inside Cyrillic text as Cyrillic look-alikes, with confidence 0.56. The engine
   now gives each word below confidence 0.6 a second chance, at most 40 words per image:
   - the word is cut out with a margin;
   - it is read with `eng` alone, and, if that reading is not confident either, with all
     three languages;
   - the text of the most confident reading takes the word's place, in the same box;
   - the word keeps the confidence of the first reading.

   The last rule matters for review. In a first version, the word took the second
   reading's confidence. On the benchmark, about half as many pages were then flagged
   for review (held-out: 12 % → 4 % clean, 12 % → 8 % scans), while the values found
   stayed the same (±0.8 points). The second reading was more confident, not more
   accurate, so it would have silenced the review flag. A word OCR was unsure of the
   first time keeps its page or image under review.

   This also applies to scanned pages, so the step 6 benchmark was run again (figures
   below).
8. **Review.**
   - Every image read gets `images_ocr` (non-blocking).
   - An image with more than 10 % of its letters and digits in unsure words is blocking
     until the user confirms they checked it (`images_ocr_low_confidence`).
   - An image the engine failed on is blocking (`images_ocr_failed`).
   - An image where OCR found no words is *not* flagged, unlike a scanned page: photos and
     logos without text are the common case. On generated photos (gradients, shapes with
     noise) Tesseract returned no words.
9. **Checked by OCR again.** Verification reads the output's images with OCR. The cache
   is keyed by image hash: an unchanged image gives back the reading the user reviewed,
   and a changed image is read afresh.

## Figures

The benchmark of ADR 0018 (`scripts/benchmark_ocr.py`, 50 documents per split, clean and
poor scan), run again with unsure words read again:

| | Held-out clean | Held-out scan | Dev clean | Dev scan |
| --- | --- | --- | --- | --- |
| Character errors | 5.7 % (5.3) | 7.5 % (7.4) | 5.2 % (5.2) | 5.6 % (5.4) |
| Kazakh letters read right | 99.1 % (99.1) | 95.7 % (95.7) | 97.9 % (97.9) | 99.5 % (99.5) |
| Values read exactly | 84.8 % (84.8) | 79.1 % (78.9) | 86.2 % (86.0) | 84.4 % (83.7) |
| Values the analyzer finds | 85.0 % (85.4) | 81.7 % (81.5) | 87.4 % (87.8) | 86.6 % (85.8) |
| ... on the true text (ceiling) | 88.8 % | 88.8 % | 91.1 % | 91.1 % |
| Pages flagged for review | 12 % (12) | 12 % (12) | 12 % (10) | 14 % (14) |
| Seconds per page (OCR only) | 1.23 (0.87) | 1.80 (1.39) | 1.28 (0.87) | 1.77 (1.37) |

In brackets: ADR 0018, without the second reading. On whole pages the second reading
changes little: values found move by less than a point either way. It costs about 0.4 s
a page, most of it on Kazakh in the Latin alphabet (about 3 s a page, with many unsure
words). It is kept for what it was added for, short Latin words in Cyrillic text on
small images (an e-mail address on a form), which the page benchmark has few of.

## Consequences

* Images in documents and image files can be anonymized. Detection is only as good as
  the OCR reading, and the product does not claim more: the report and the window say
  which images were read, and every image read gets a warning to check it.
* An image drawn rotated on a PDF page is read as it is stored. Tesseract does not turn
  it, so its text is misread, usually with low confidence, which flags the image for
  review.
* Some images are not read at all: inline images in a PDF content stream (they have no
  object), images inside annotation appearances, and EMF, WMF, SVG, GIF and TIFF images
  in DOCX and XLSX. Images in other formats are reported; inline images and annotation
  appearances are not.
* Changed images can lose quality or grow:
  - a changed JPEG is encoded again at quality 95, a small loss;
  - a changed PDF image is stored losslessly (Flate) unless it was a JPEG, so it can grow;
  - a changed CMYK or ICC-based image becomes RGB.
* Placeholders in images are drawn in Helvetica. The default placeholders are Latin
  (`[PERSON_001]`); a Cyrillic replacement typed in review leaves the area blank, with a
  warning.
* Reading an image took 0.4 s for a small form and 1.3 s for a page-sized one (M-series
  CPU). Verification reads each changed image again.
* No new dependency.
