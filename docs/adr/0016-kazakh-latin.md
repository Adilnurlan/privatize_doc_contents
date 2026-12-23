# 0016. Kazakh in the Latin alphabet: read through a Cyrillic transliteration

Status: accepted, 2026-12-23 (Phase 4, step 4). Extends 0014 and 0015.

## Context

Kazakh text in Latin letters was detected as English. The English spaCy model then
looked for names in it, and none of the Kazakh rules ran: addresses, organizations,
dates in words. Values in any script were still found: identifiers, e-mail addresses,
phone numbers.

On generated Kazakh documents in Latin letters (held-out, 25 per kind), the share found
before this step:

| | Found exactly (F1) | Characters removed (cover) |
| --- | --- | --- |
| names | 28.9 % | 71.2 % |
| addresses | 0 % | 39 % |
| organizations | 0 % | 21 % |
| dates of birth | 36.1 % | 16.7 % |

The XLM-R KazNERD model was trained on Cyrillic text. We ran it on the first 3 000
sentences of the KazNERD test set, written in Latin letters (369 names). Name F1:

| Text the model sees | 2021 alphabet | 2018 alphabet |
| --- | --- | --- |
| Cyrillic (the original) | 98.5 % | 98.5 % |
| Latin, as written | 64.3 % | 61.1 % |
| Latin turned back into Cyrillic by the rules below | 97.7 % | 97.7 % |

Two Latin alphabets are in use: the 2021 version (ä ğ ñ ö ū ü ş, ``ı`` for і) and the
2018 version (á ǵ ń ó ú ý, ``ı`` for и, "sh", "ch"). The owner chose to support both.

## Decision

* `engine/core/kazakh_latin.py` transliterates Latin Kazakh to Cyrillic and keeps the
  offset of every character. It chooses the version from the text: 2018 if signs of
  2018 outnumber letters found only in 2021, else 2021. Some letters are ambiguous:
  * one Latin letter can stand for two Cyrillic ones (``i`` for и and й in 2021, ``h``
    for х and һ);
  * a passport-style ``y`` or ``i`` can stand for й or я.

  Position decides these: Kazakh has no vowel right after another, so ``Qairat`` is
  Қайрат, ``Daniiar`` and ``Daniyar`` are Данияр, ``auyl`` is ауыл. E-mail addresses,
  links and codes that mix letters and digits (``KZ43``, ``996U``) are left in Latin
  letters.
* The language detector calls a Latin sentence Kazakh when enough of its words carry a
  letter of either Kazakh Latin alphabet, a ``q`` that is not ``qu``, or a Kazakh
  function word. A Latin sentence with no frequent English word and no Kazakh sign
  ("tel.: …, el. poshta: …") takes the language of its neighbours.
* The analyzer reads a Kazakh run in Latin letters twice:
  * as written, for the identifiers, e-mail addresses, phone numbers and the like;
  * in its transliteration, with the Kazakh model and rules, for names, organizations,
    addresses and dates.

  The spans found in the transliteration are moved back to the Latin text. The user
  sees and replaces only the original text; the transliteration is never shown or
  written anywhere.
* Names compare by a spelling skeleton (`person_names.skeleton`), so that one person
  keeps one placeholder across spellings: Сәрсенбаев, Сарсенбаев, Särsenbaev and
  Sarsenbayev; Рахымов and Рахимов; Бауыржан and Baurzhan.
  * A Kazakh name in Latin letters is read in its Cyrillic transliteration, with
    endings and patronymic.
  * A passport spelling is read the same way when its surname or patronymic has a
    Russian or Kazakh shape (Aliev, Kenzhebaeva, Maratuly).
  * Other Latin names, such as English ones, are read as written.

## Consequences

The generator writes its Kazakh templates in Latin letters too (`kk-latn`, the 2021 and
2018 versions in turn). Held-out, 25 per kind:

| `kk-latn` | before | after |
| --- | --- | --- |
| names F1 / cover | 28.9 % / 71.2 % | 98.9 % / 99.4 % |
| addresses F1 | 0 % | 100 % |
| organizations F1 | 0 % | 99.3 % |
| dates of birth F1 | 36.1 % | 100 % |
| split (one person, several placeholders) | 81.2 % | 4.1 % |

All languages:

* split: 21.4 % → 2.4 % (mixed documents 42.3 % → 7.3 %);
* merged: 0 % before and after;
* all types F1: 86.4 % → 97.8 %.

The other languages are unchanged, and the analysis time is the same (117 ms per sample).

Known limits:

* The 2018 "sh" stands for both ш and с + х: "Ashat" (Асхат) reads Ашат. It still
  matches its other Latin forms, but not the Cyrillic Асхат.
* The 2017 apostrophe version is not supported. The owner chose 2021 and 2018 only.
* The rules are tuned on generated documents written by the same transliteration. The
  KazNERD figures are the independent check: 97.7 % against 98.5 % in Cyrillic.
* The skeleton is looser than any spelling. Two people whose names differ only in a
  letter it folds (ы / и, ь) would compare equal. In the measurements, merges stayed
  at 0 %.
