# 0015. Forms of names by rules, not pymorphy3; one placeholder per person

Status: accepted, 2026-12-23 (Phase 4, step 3). Changes the plan of Phase 4, step 3
(pymorphy3); extends the placeholder keys of Phase 1.

## Context

A person's name takes many forms in one document: "Сапаров Ержан Болатович", "Сапарова
Ержана Болатовича", "Сапаров Е.Б.", "Ержан Сапаровтың", "Уважаемый Ержан Болатович".
Until now each form was its own value. Each form got its own placeholder, and the reader
of the output saw several people. Step 1's measurement on generated documents gave this
"split" rate: 94 % of people named more than once (100 % in Russian, Kazakh and mixed
documents, 65 % in English).

The plan named pymorphy3 for Russian lemmas. Its library is MIT, but its dictionary data
is under CC BY-SA 3.0. The product would carry an attribution notice, and a modified
dictionary would have to be distributed under the same license. Kazakh case endings need
rules in any case: pymorphy3 does not know Kazakh. The owner chose rules.

## Decision

`engine/core/detection/person_names.py` reads names by rules, with no dictionary:

* Russian surnames in -ов / -ев / -ин / -ын / -ский / -цкий and their feminine forms.
  Other surnames: a man's declines like a noun (Ким, Кима), a woman's does not. Surnames
  in -ко / -их / -ых do not decline.
* First names by their ending, with Павел, Лев, Пётр (fleeting vowels) and the men's
  names in -а / -я (Никита, Илья). A woman's name ending in a consonant does not
  decline (Айгерим, Айгуль).
* Patronymics in -ович / -евич / -ич / -овна / -евна / -ична, and Kazakh -ұлы / -қызы.
  Both are compared by the father's name: "Асхатович" and "Асхатұлы" are one.
* Kazakh case endings on the last word, by vowel harmony and the last sound
  ("Сәрсенбаевтың", "Әлиевке", "Ержанмен").
* The words of a Russian name agree in case and sex. This removes most ambiguity:
  "Сапарова Ержана" is a man in the genitive, "Сапарова Айгерим" is a woman.

Propagation searches for the other forms of every name with a surname and a first name.
It searches for full forms at the full score and for the surname alone at the lower
score of a part. Only -ов / -ин / -ский surnames are searched alone: they are seldom
anything else.

Placeholders go by person:

* Names with a surname and a first name are one person when nothing in them disagrees
  and they share a part. A name that could be two known people joins neither.
* A surname with initials joins the one person it could be. "Омарова А.А." (Омаров in
  the genitive, or Омарова) is decided by the document: it joins whichever of the two is
  there, and neither if both are.
* A surname alone, a first name alone, or a first name with a patronymic joins a person
  only when it could be no one else and every part of it is known of that person.
  Initials count as known only in pairs: "Михаил Сергеевич" joins "Алексеев М.С.",
  "Михаил" alone does not. A surname alone that the document cannot decide ("Иванова")
  joins no one.
* A part of a name that is a piece of a longer name found only in part ("Andrew" of
  "Walker, Andrew") joins no one.

## The undecided initials: a change to the plan

The plan said: a name its own words do not decide joins no one. Kept literally, every
woman signing with initials ("Омарова А.А.") stayed apart, the most common form in
Russian documents. The rule above lets the document decide instead.

The case it can still get wrong:

* a man is in the document by his full name;
* his wife, with the same initials, is there only as "Омарова А.А.".

That needs two people with one surname and both initials alike, one of them named only by
initials. A surname alone stays under the strict rule. "Омаров Асхат" next to a wife
named only "Омарова" is a much likelier pair.

## Consequences

Generated documents, 25 per language and kind (`scripts/benchmark.py --generated …
--count 25 --placeholders`). Both runs use the same generator; "before" is the code of
step 2:

| | split before | split after | merged before | merged after |
| --- | --- | --- | --- | --- |
| ru, held-out | 100 % | 0 % | 0 % | 0 % |
| kk, held-out | 100 % | 0 % | 0 % | 0 % |
| mixed, held-out | 100 % | 42.3 % | 0 % | 0 % |
| en, held-out | 64.9 % | 0 % | 0 % | 0 % |
| all, held-out | 93.8 % | 12.3 % | 0 % | 0 % |
| all, dev | 94.1 % | 18.8 % | 0 % | 0 % |

The splits left are one name in two spellings ("Рахымов" / "Рахимов", "Бауыржан" /
"Бауржан", "Sarsenbaev"): transliteration is step 4. PERSON detection stays where it was
(held-out exact F1 94.0 % → 94.3 %), and so does the time (116 ms per sample).

The generator now gives the people of one sample different first names and surnames.
Before, "Dear Emily" next to "Emily Morgan" could be a second Emily, a riddle no reader
solves.

Known limits:

* A rare name outside the rules (an irregular surname, a foreign name that declines) is
  read as the rules read it. At worst it is not linked; disagreement keeps two people
  apart.
* Names in two scripts stay two placeholders until step 4.
* A name the rules cannot read keeps the key of its text, as before. Examples: four
  words or more, or a word in lower case.
