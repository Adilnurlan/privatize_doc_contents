import itertools

import pytest

from engine.core.detection.language import (
    ScriptLanguageDetector,
    language_runs,
    split_sentences,
)
from engine.core.document_ir.models import Language

detect = ScriptLanguageDetector().detect


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The contract was signed by John Smith in London.", Language.EN),
        ("Договор подписан Иваном Петровым в Москве.", Language.RU),
        ("Келісімшартқа Нұрлан Әбдіқадыров қол қойды.", Language.KK),
        ("Бүгін ауа райы жақсы болады деп күтілуде.", Language.KK),
        # A Kazakh name inside a long Russian sentence does not make it Kazakh.
        ("Договор на поставку оборудования подписал директор Нұрлан Серікбаев вчера.", Language.RU),
        ("Сотрудник Әлібек Құдайбергенов уволен по собственному желанию.", Language.RU),
        # A name with a Kazakh case ending is Kazakh grammar, not just a Kazakh name.
        ("Ерлан Сәрсенбаевтың байланыс телефоны: +7 702 345 67 89.", Language.KK),
        ("Нұрланға хат жібердім.", Language.KK),
        # A Kazakh name with a Russian case ending stays Russian.
        ("Документы передать Нұрлан Әбдіқадырову до пятницы.", Language.RU),
        ("Ответственный: Ақа Серік, тел. 8 701 000 00 00.", Language.RU),
        ("Мен бүгін жұмысқа бардым деп айтты.", Language.KK),
        ("ҚАЗАҚСТАН РЕСПУБЛИКАСЫ ҮКІМЕТІНІҢ ҚАУЛЫСЫ", Language.KK),
        ("ПРАВИТЕЛЬСТВО РЕСПУБЛИКИ КАЗАХСТАН", Language.RU),
        ("Банк: АО «Kaspi Bank», БИК CASPKZKA.", Language.RU),
        ("Please contact Иван Петров about the invoice today.", Language.EN),
        ("12345 678 !!!", Language.UNKNOWN),
    ],
)
def test_detect(text: str, expected: Language) -> None:
    assert detect(text) is expected


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("Первое предложение. Второе предложение.", 2),
        ("Подписал Иванов И. И. Петров согласен.", 1),  # never split right after an initial
        ("Подписал Иванов И. И., Петров согласен. Дата ниже.", 2),
        ("Адрес: г. Алматы, ул. Абая, д. 10. Тел. указан ниже.", 2),
        ("Dr. Smith arrived. Mr. Brown left!", 2),
        ("ИИН 900101300126. Телефон +7 701 123 45 67.", 2),
        ("Без точки", 1),
        ("Вопрос? Ответ! «Цитата» здесь.", 3),
        ("Dear Anna Petrova,\n\nВысылаю документы.", 2),  # a blank line ends a paragraph
        ("Строка без точки\r\n\r\nследующий абзац", 2),
        ("Иванов\nИван подписал", 1),  # a single line break is a wrapped line
        # No split after initials written together, nor before a small letter.
        ("Работа под руководством Ж.Б. Сулейменовой. Итог ниже.", 2),
        ("Acme Holdings Inc. as the Supplier agrees. The rest follows.", 2),
        ("Signed by Acme Holdings Inc. The rest follows.", 2),
        ("He left etc. and came back. Then he wrote.", 2),
    ],
)
def test_split_sentences(text: str, count: int) -> None:
    spans = split_sentences(text)
    assert len(spans) == count
    assert "".join(text[s:e] for s, e in spans) == text  # no text lost


def test_runs_cover_text_and_switch_language() -> None:
    text = (
        "Договор заключён в городе Алматы между сторонами. "
        "Келісімшартқа екі тарап та қол қойды және мөрін басты. "
        "The English translation is attached below."
    )
    runs = language_runs(text)
    assert [r.language for r in runs] == [Language.RU, Language.KK, Language.EN]
    assert runs[0].start == 0
    assert runs[-1].end == len(text)
    for left, right in itertools.pairwise(runs):
        assert left.end == right.start


def test_greeting_paragraph_keeps_its_language() -> None:
    text = "Dear Anna Petrova,\n\nВысылаю документы по проекту. Контакт указан ниже."
    assert [r.language for r in language_runs(text)] == [Language.EN, Language.RU]


def test_short_sentences_join_neighbour_run() -> None:
    text = "Ок. Договор подписан сторонами в городе Астана. Да."
    runs = language_runs(text)
    assert [(r.start, r.end, r.language) for r in runs] == [(0, len(text), Language.RU)]


def test_text_without_letters_uses_default() -> None:
    assert language_runs("+7 701 123 45 67")[0].language is Language.RU
