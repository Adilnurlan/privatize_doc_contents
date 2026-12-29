# 0040. Numbers of ID cards: more labels, groups, and far from the label

Status: accepted, 2026-12-29. Changes the rule for `KZ_ID_CARD` of 0017.

## Context

The manual test of 0.10.3: the number of an ID card (удостоверение личности) is not always
found. The number is nine digits without a check digit, so the rule asked for a label right
before it. It knew nine Russian and four English labels, a gap of 25 characters without
digits, and nine digits written together. Of 92 ways to write a label and a number, 39 were
found. Not found, among others: "уд. личн. №", "УЛ №", "документ, удостоверяющий личность",
"удостоверение личности, выданное МВД РК 12.03.2019, № …", "№ … выдано МВД РК", "012 345
678", and any table whose title was not one of nine.

The check of the output had the opposite fault: a number of an order in the first column,
under the title "Удостоверение личности" of the last one, was taken for a card that was
left, and the export was refused.

## Decision

* **Labels** are patterns, not a list: the short forms ("удост-ие", "уд. личн."), the
  grammatical forms, "документ, удостоверяющий личность", Kazakh words with the letters of
  another keyboard ("куəлiк"). Whose card it is ("гражданина РК", "гр-на Республики
  Казахстан") belongs to the label and takes no distance.
  "УЛ" (also a street), "Уд. №", "Документ №", "ID" count right before the number only, and
  only with the shape of a card: a zero first, and not three more ("000000123" is a bill's).
* **Between the label and the number** the date of issue and who issued it may stand. No
  other digits, no other document ("доверенность", "договор"), no blank line.
* **Groups**: "012 345 678", "0123 45678", a digit in each box of a form, a line break
  between the groups. Without a zero first and without "№" it is a sum.
* **Far from the label.** A document that names an ID card anywhere, or the ministry that
  issues them ("МВД РК", "ҚР ІІМ", "кем выдан"): every number of the shape is a candidate
  there, as with vehicles (0038). Not after the label of another number, nor under or right
  of its title ("БИК", "№ заказа", "Код"), unless the cell itself names a card.
* **Titles** of columns and form fields may say more ("№ уд. личности, кем и когда
  выдано"), and so may the cell ("012345678 от 12.03.2019, МВД РК"): the number in it is the
  value. Under such a title eight digits are a card whose zero a spreadsheet lost; the two
  spellings share a placeholder. "Номер документа" makes a number of the shape one.
* **The check of the output** takes a number for a card left there only after a label on its
  own line, in its own cell. The known values are looked for everywhere, as before.

## Measured

Random invented documents in DOCX, XLSX, CSV, TXT and PDF with and without lines: people's
cards in sentences, tables and forms, next to orders and sums.

| | 0.10.3 | Now |
| --- | --- | --- |
| Numbers left in the file | 479 of 785 | 0 of 726 |
| Exports refused | 13 of 162 | 0 of 147 |
| Other numbers hidden | 0 | 0 |

On generated scans in five languages: 89 of 94 numbers are found, 54 before. The
rest are labels OCR read wrongly, most of them Kazakh in Latin letters.

The phrases and titles are those the rule was written for, so this says that they are
covered in every format, not how often real documents use others.

False finds: none in 348 million characters of documentation and code on a developer's
computer, mostly English.

## Consequences

* Not found: a number in a document that names neither a card nor the ministry, without a
  label of its own; a number that lost its zero in a spreadsheet under "Номер документа",
  when nothing else names a card; a label OCR read wrongly on a scan, when nothing else in the document names a
  card.
* In a document that names an ID card, another number of nine digits with a zero first and no
  label of its own is hidden too, until a person keeps it: a Russian БИК far from its title.
