# 0038. Numbers of vehicles: the plate, the VIN, the registration certificate

Status: accepted, 2026-12-29. Extends 0012 and 0017.

## Context

A sales contract of a car, a power of attorney or a trip sheet names the vehicle by its
plate, its VIN or body number and its registration certificate (техпаспорт, СРТС; in
Russia СТС and ПТС). Each leads to the owner through a register, as a phone number does.
No rule found them: of 441 such numbers in 150 generated documents, 0.10.2 hid none.

## Decision

Three new types, all on by default:

| Type | Shape | Evidence |
| --- | --- | --- |
| `VEHICLE_PLATE` | Kazakhstan since 2012, a person's: `123 ABC 02`, region 01 to 20 | the shape |
| | Russia: `А123ВС 77` | the shape |
| | an organization's, `123 AB 02`; before 2012, `A 123 BCD` | a plate label before it, or a vehicle or a make named earlier on the line |
| | any other code of 5 to 9 letters and digits: trailers, motorcycles, other countries | a plate label right before it |
| `VIN` | 17 characters without I, O, Q | the check digit; or a label; or four digits at the end and letters both among the first three characters and after them |
| | a VIN in groups, a body or chassis number, `JZX100-0012345` | a label |
| `VEHICLE_CERTIFICATE` | Kazakhstan: two letters and eight digits; Russia: `99 12 345678`, `78 УВ 123456`; an electronic one, 15 digits | a label |

* **The check digit of a VIN proves, and does not disprove.** It is obligatory in North
  America and China only (49 CFR 565.15); cars made for Russia and Kazakhstan often have
  another character there.
* **A plate's letters are written in Latin or in the Cyrillic letters of the same look.**
  Both are read, and one key (`vehicle_key`) stands for all spellings of a number:
  `123 ABC 02`, `123авс02` and `123-ABC-02` are one value with one placeholder. O is read
  as 0 and I as 1.
* **Copies are found by the key**, also without a label ("123АВ02" after "Госномер 123 AB
  02"), and the check of the exported file looks for them the same way.
* **Units.** "100 USD 15" and "150 KG 10" have the shape of a plate. Letters that are a
  currency or a unit do not count when spaces part them from both numbers.
* **Far from the label.** A table of a PDF without lines is read as one paragraph, with
  the title "Госномер" far from the values. So when a label stands anywhere in a document,
  numbers of the known shapes with letters, in capitals, are candidates in all of it
  (`vehicle_hints`), but not right after the name of something else ("накладная
  TK04827165").
* **Legal forms.** AB and АО are forms of organizations and letters of plates: an
  organization that ends inside a plate is dropped.
* **Labels.** A number right after the label of a vehicle's document is no passport and no
  phone number: "СТС 9912 345678" is a valid Russian phone number.
* **The scan of the output is stricter.** Its lines are not those of the source, and it
  reads the XML of office files, where Word writes eight hexadecimal digits for paragraphs
  and lists (`C310EC42`). So there a vehicle on the line, a code of no known shape, a line
  break inside a number and eight hexadecimal digits without a label count for nothing.
  Without this rule no file made by python-docx could be exported.

## Sources of the formats

The plates: published descriptions of the standard of 2012 and of the regions added in 2022.
The VIN: 49 CFR 565.15 for the check digit. The certificate of Kazakhstan: two unofficial
sites that agree; no official description was found. The Russian certificates: general
knowledge, not checked against a source. The labels make up for it: a certificate is
reported only after one.

## Measured

Generated documents, held-out values, a new kind "vehicle" in every language (150
documents), and 300 documents of the other kinds:

| | 0.10.2 | Now |
| --- | --- | --- |
| `VEHICLE_PLATE` (150), found exactly | 0 | 150 |
| `VIN` (141) | 0 | 141 |
| `VEHICLE_CERTIFICATE` (150) | 0 | 150 |
| The other kinds: documents with any difference | | 0 of 300 |

The templates were written with the recognizers, so this says that their phrasings are
covered, with other values.

Invented lists of cars in PDF, 24 plates and certificates in each: with lines and without
them every number was found (4 608 of 4 608 without lines; before the rule "far from the
label" a quarter was).

False finds: one in 51 million characters of texts on a developer's computer
(documentation, licences, manuals, mostly English), and that one was an example of a plate.

## Consequences

* Not found: an organization's plate or one from before 2012, and a certificate, in a
  document without any label of one; a VIN without a label that is wrongly typed;
  the number of an engine; driving licences; a plate whose letters are a unit, written with
  spaces, without a label next to it and not alone on its line ("150 KG 10").
* A code such as `100MLX01` in a list of goods is taken for a plate. It is hidden until a
  person keeps it.
* A make of a car may be taken for a name by the English model ("Hyundai Accent"). That was
  so before; nothing leaks.
* In a photograph of a car the plate is not found, unless OCR reads it.
* **Scans are worse.** Of 236 numbers in generated scans of five languages 183 are found:
  plates 70 of 80, VINs 60 of 76, certificates 53 of 80. One letter or digit read wrongly
  ("O" for "0", "ЕЗ95" for "Е395") breaks the shape or the label. Such a page has to be
  read by a person.
