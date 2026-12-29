# 0039. A search in the document, in the review

Status: accepted, 2026-12-29. Extends 0028 and 0030.

## Context

The review had a field that searched the list of found values. A person who wants to know
whether a name is still somewhere in the document had to read all of it, or to export it
and look with Cmd+F in another program.

## Decision

**One field for both.** Cmd+F (Ctrl+F elsewhere) leads to the field of the list. What is
typed filters the values, as before, and is looked for in the text from two characters on.
Enter and Shift+Enter walk through the places, each of them is listed with the words
around it, and says what becomes of it: it will be hidden, not all of it will, or it stays
in the file. A text that is not in the list can be hidden at once, as before.

**The window searches, not the engine.** It holds the text of the blocks already. A search
of 11 million characters takes 5 to 60 ms, so each letter typed can search again. Nothing
of what a person looks for leaves the window: it is not sent to the engine and not kept.

**It must not say "no such text" of a text that is there.** So parts of words are found, in
any case; е finds ё; a dash, a quotation mark and a space find every kind of them; a word
broken over a line is found whole, and so is a phrase that starts in one block and ends in
the next (`review/search.ts`). Up to 2 000 places are shown, and the window says when there
are more.

**Where a place is on a page, only the engine knows.** `POST /documents/{id}/places` takes
pieces of the text by block and offsets and answers with their lines on the pages, like
`/layout` does for detections. Both SDKs have it as `places_of` / `placesOf`.

**What will be hidden is said with care.** A place is "hidden" only when every letter and
digit of it lies in a hidden value, in a QR code with one, or under a painted area; else it
says that a part stays.

## Consequences

* Handwriting, stamps and photos are not found: there is no text. On a scan only what the
  OCR read is found, with its mistakes.
* The search does not look for other forms of a word or for a number written with other
  spaces ("+77011234567" does not find "+7 701 123 45 67"). The engine does both for values
  that are hidden.
* A part of a word is found, but only whole words can be hidden.
