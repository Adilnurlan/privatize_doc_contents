"""Organizations by legal form (ORGANIZATION). Every organization here is invented."""

import time

import pytest

from engine.core.detection.conflicts import resolve_conflicts
from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.detection.propagation import propagate
from engine.core.document_ir.models import Language
from engine.core.document_ir.text_builder import build_text_document
from engine.recognizers.base import DETECTION_METHOD_KEY
from engine.recognizers.common.organization import (
    OrganizationRecognizer,
    find_organizations,
    is_legal_form,
    organization_key,
    organization_name,
    same_organization,
)
from engine.recognizers.ner.spacy_ner import refine_organization_span, refine_person_span
from tests.detection.helpers import found, results


@pytest.fixture
def recognizer() -> OrganizationRecognizer:
    return OrganizationRecognizer("ru")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # a form, then the quoted name
        ("ТОО «Каспий Технолоджи», в лице директора", ["ТОО «Каспий Технолоджи»"]),
        ("заключили с АО «Банк Примерный».", ["АО «Банк Примерный»"]),
        ('ООО "Северный Ветер" и ПАО «Альфа»', ['ООО "Северный Ветер"', "ПАО «Альфа»"]),
        ("АО «НК «Жолдас Газ»» сообщило", ["АО «НК «Жолдас Газ»»"]),
        ("ГКП на ПХВ «Алматы Су Сервис»", ["ГКП на ПХВ «Алматы Су Сервис»"]),
        ("ИП «Айгерим Флора»", ["ИП «Айгерим Флора»"]),
        (
            "Товарищество с ограниченной ответственностью «Медеу Трейд»",
            ["Товарищество с ограниченной ответственностью «Медеу Трейд»"],
        ),
        ("акционерного общества «Тест Банк»", ["акционерного общества «Тест Банк»"]),
        # the quoted name, then a Kazakh or English form
        ("«Алтын Дала» ЖШС директоры", ["«Алтын Дала» ЖШС"]),
        ("«Сарыарқа Энерго» АҚ-мен шарт", ["«Сарыарқа Энерго» АҚ"]),
        (
            "«Көктем Құрылыс» жауапкершілігі шектеулі серіктестігі",
            ["«Көктем Құрылыс» жауапкершілігі шектеулі серіктестігі"],
        ),
        ("«Gamma» LLP", ["«Gamma» LLP"]),
        # a form that is never anything else, then capitalised words
        ("ТОО Нурлы Сервис, БИН 170540005616", ["ТОО Нурлы Сервис"]),
        ("АО Казтест и ТОО Kbeta", ["АО Казтест", "ТОО Kbeta"]),
        ("ТОО Альфа Плюс и ТОО «Бета»", ["ТОО Альфа Плюс", "ТОО «Бета»"]),
        # capitalised words, then an English or European form
        ("between Acme Ltd and Beta Inc. on", ["Acme Ltd", "Beta Inc."]),
        ("Globex Corporation signed", ["Globex Corporation"]),
        ("The Contractor Acme Ltd shall", ["Acme Ltd"]),
        ("Acme, LLC", ["Acme, LLC"]),
        ("Bluefin Analytics LLC, a company", ["Bluefin Analytics LLC"]),
        ("Kbeta Bank JSC", ["Kbeta Bank JSC"]),
        ("Müller Werke GmbH", ["Müller Werke GmbH"]),
        # a line of a name, a comma and the form, as job sites write it
        (
            "Опыт работы\nЦентр цифровых решений, ТОО\nwww.example.kz",
            ["Центр цифровых решений, ТОО"],
        ),
        # The label is not a part of the name.
        ("Работодатель: Ромашка, ТОО", ["Ромашка, ТОО"]),
        ("Поставщик:  Центр цифровых решений, ТОО", ["Центр цифровых решений, ТОО"]),
        ("Стороны: Заказчик, ТОО", []),
        (
            "Адрес: Алматы\nНазвание: Ромашка, ТОО",
            ["Ромашка, ТОО"],
        ),
        ("Северный ветер, АО\r\n", ["Северный ветер, АО"]),
    ],
)
def test_organizations(recognizer: OrganizationRecognizer, text: str, expected: list[str]) -> None:
    assert found(recognizer, text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Участник ТОО вправе выйти из товарищества.",
        "Акционеры АО получают дивиденды.",
        "Министерство финансов утвердило правила.",
        "The Supreme Court ruled. The LLC must file a report.",
        "ИП Иванов И.И.",  # a person's name: left to PERSON
        "ТОО «[PERSON_001]»",  # a placeholder is no name
        "ТОО «█████»",
        "ТОО «»",
        "Ltd. Inc. LLC",
        "согласно Закону «Об акционерных обществах»",
        "Компания, ТОО",
        "Работал в Альфа, ТОО, затем",  # not a line of its own
        "Иванов, ТОО и партнёры",
    ],
)
def test_not_organizations(recognizer: OrganizationRecognizer, text: str) -> None:
    assert found(recognizer, text) == []


def test_a_sentence_ends_after_the_form() -> None:
    def spans(text: str) -> list[str]:
        return [text[o.start : o.end] for o in find_organizations(text)]

    assert spans("signed with Redwood Harbor Ltd.\nNext") == ["Redwood Harbor Ltd"]
    assert spans("signed with Redwood Harbor Ltd. Then") == ["Redwood Harbor Ltd"]
    assert spans("Redwood Harbor Ltd. and Acme") == ["Redwood Harbor Ltd."]
    assert spans("Acme S.p.A.\n") == ["Acme S.p.A."]


def test_quoted_names_are_validated(recognizer: OrganizationRecognizer) -> None:
    quoted, bare = results(recognizer, "ТОО «Альфа» и ТОО Бета Плюс")
    assert quoted.score == 0.85
    assert quoted.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN_VALIDATED
    assert bare.score == 0.75
    assert bare.recognition_metadata[DETECTION_METHOD_KEY] == DetectionMethod.PATTERN


def test_quoted_only_for_verification() -> None:
    scanner = OrganizationRecognizer("ru", quoted_only=True)
    assert found(scanner, "ТОО Альфа Плюс и ТОО «Бета»") == ["ТОО «Бета»"]
    assert found(scanner, "Acme Ltd") == []


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("ТОО «Каспий Технолоджи»", "«Каспий Технолоджи» ЖШС"),
        ("ТОО «Каспий Технолоджи»", "Каспий Технолоджи LLP"),
        (
            "ТОО «Каспий Технолоджи»",
            "Товарищество с ограниченной ответственностью «Каспий  технолоджи»",
        ),
        ("АО «Альфа»", "«Альфа» АҚ"),
        ("АО «Альфа»", "Альфа JSC"),
        ("Acme Ltd", "Acme Ltd."),
        ("Центр цифровых решений, ТОО", "ТОО «Центр цифровых решений»"),
    ],
)
def test_one_organization_in_any_language(a: str, b: str) -> None:
    assert organization_key(a) == organization_key(b)


def test_keys_and_names() -> None:
    assert organization_key("ТОО «Альфа»") != organization_key("АО «Альфа»")
    assert organization_key("Альфа") == "|альфа"
    assert organization_name("ТОО «Медеу Трейд»") == "Медеу Трейд"
    assert organization_name("Медеу Трейд") is None
    # A name without a form is the organization of that name with any one form.
    assert same_organization(organization_key("ТОО «Альфа»"), organization_key("Альфа"))
    assert not same_organization(organization_key("ТОО «Альфа»"), organization_key("АО «Альфа»"))


def test_legal_forms_alone() -> None:
    assert all(is_legal_form(v) for v in ("ТОО", " АО ", "LLC", "ЖШС", "акционерное общество"))
    assert not any(is_legal_form(v) for v in ("ТОО «Альфа»", "Kaspi", "Министерство"))


def test_model_spans() -> None:
    text = "Участник ТОО вправе; Kbeta.kz"
    assert refine_organization_span(text, 9, 12) == []
    assert refine_organization_span(text, 21, 29) == [(21, 29)]
    # A party of a contract is no person's name; a surname that looks like one is.
    for role in ("Исполнитель", "Заказчика", "Сторонами", "Party"):
        assert refine_person_span(role, 0, len(role)) == []
    assert refine_person_span("Ответчик Омарова", 0, 16) == [(0, 16)]
    # A city or a country is no name; one that is a name too stays.
    for place in ("Алматы", "Astana", "Казахстан"):
        assert refine_person_span(place, 0, len(place)) == []
    assert refine_person_span("Paris", 0, 5) == [(0, 5)]


@pytest.mark.parametrize(
    "text",
    [
        "ТОО " + "А-" * 20000,
        "A-" * 20000 + " Ltd",
        "ТОО " + "1" * 50000,
        "1" * 50000 + " Ltd",
        "Альфа " * 20000,
        "Acme and " * 20000 + "Ltd",
        "ТОО «" * 5000,
        "АО «" + "«Б» " * 5000,
        "товарищество с ограниченной ответственностью " * 3000,
    ],
)
def test_long_runs_are_linear(text: str) -> None:
    start = time.perf_counter()
    find_organizations(text)
    assert time.perf_counter() - start < 2.0


# --- suggestions, propagation, conflicts --------------------------------------------

TEXT = (
    "ТОО «Медеу Трейд» заключило договор.\n\n"
    "Медеу Трейд обязуется поставить товар, а Медеу Трейд оплатит. Медеу — район."
)
DOC = build_text_document(TEXT)


def entity(
    value: str,
    method: DetectionMethod,
    *,
    entity_type: str = "ORGANIZATION",
    block: str = "b1",
    occurrence: int = 0,
    suggestion: bool = False,
) -> DetectedEntity:
    text = DOC.block(block).text
    start = -1
    for _ in range(occurrence + 1):
        start = text.index(value, start + 1)
    return DetectedEntity(
        entity_type=entity_type,
        original_text=value,
        block_id=block,
        start=start,
        end=start + len(value),
        score=0.85,
        language=Language.RU,
        location=DOC.location(block, start),
        detection_method=method,
        recognizer="OrganizationRecognizer" if method is not DetectionMethod.NER else "spacy:t",
        suggestion=suggestion,
    )


def run(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    return propagate(entities, DOC, lambda _block, _offset: Language.RU)


def values(entities: list[DetectedEntity]) -> list[tuple[str, str, str, bool]]:
    return sorted((e.block_id, e.entity_type, e.original_text, e.suggestion) for e in entities)


def test_the_name_spreads_without_its_form() -> None:
    result = run([entity("ТОО «Медеу Трейд»", DetectionMethod.PATTERN_VALIDATED)])
    added = [e for e in result if e.detection_method is DetectionMethod.PROPAGATED]
    assert values(added) == [
        ("b2", "ORGANIZATION", "Медеу Трейд", False),
        ("b2", "ORGANIZATION", "Медеу Трейд", False),
    ]
    assert all(e.recognizer.startswith("propagated-part:") for e in added)


def test_a_one_word_place_does_not_spread() -> None:
    doc = build_text_document("ТОО «Казахстан» и Казахстан. ТОО «Нурлы» и Нурлы.")
    sources = [
        DetectedEntity(
            entity_type="ORGANIZATION",
            original_text=value,
            block_id="b1",
            start=doc.blocks[0].text.index(value),
            end=doc.blocks[0].text.index(value) + len(value),
            score=0.85,
            language=Language.RU,
            location=doc.location("b1", 0),
            detection_method=DetectionMethod.PATTERN_VALIDATED,
            recognizer="OrganizationRecognizer",
        )
        for value in ("ТОО «Казахстан»", "ТОО «Нурлы»")
    ]
    result = propagate(sources, doc, lambda _b, _o: Language.RU)
    assert [e.original_text for e in result[2:]] == ["Нурлы"]


def test_a_rule_name_claims_what_a_suggestion_of_it_would() -> None:
    rule = entity("ТОО «Медеу Трейд»", DetectionMethod.PATTERN_VALIDATED)
    suggestion = entity("Медеу Трейд", DetectionMethod.NER, block="b2", suggestion=True)
    result = resolve_conflicts(run([rule, suggestion]), DOC)
    assert values(result) == [
        ("b1", "ORGANIZATION", "ТОО «Медеу Трейд»", False),
        ("b2", "ORGANIZATION", "Медеу Трейд", False),
        ("b2", "ORGANIZATION", "Медеу Трейд", False),
    ]


def test_a_suggestion_spreads_as_a_suggestion() -> None:
    suggestion = entity("Медеу Трейд", DetectionMethod.NER, block="b2", suggestion=True)
    added = run([suggestion])[1:]
    assert values(added) == [
        ("b1", "ORGANIZATION", "Медеу Трейд", True),
        ("b2", "ORGANIZATION", "Медеу Трейд", True),
        ("b2", "ORGANIZATION", "Медеу Трейд", True),
    ]


def test_a_rule_name_takes_over_a_model_tag_inside_it() -> None:
    rule = entity("ТОО «Медеу Трейд»", DetectionMethod.PATTERN_VALIDATED)
    person = entity("Трейд", DetectionMethod.NER, entity_type="PERSON", block="b2")
    result = resolve_conflicts(run([rule, person]), DOC)
    assert values(result) == [
        ("b1", "ORGANIZATION", "ТОО «Медеу Трейд»", False),
        ("b2", "ORGANIZATION", "Медеу Трейд", False),
        ("b2", "ORGANIZATION", "Медеу Трейд", False),
    ]


def test_a_rule_value_inside_the_name_is_not_taken_over() -> None:
    rule = entity("ТОО «Медеу Трейд»", DetectionMethod.PATTERN_VALIDATED)
    other = entity("Трейд", DetectionMethod.PATTERN, entity_type="ACCOUNT", block="b2")
    result = values(run([rule, other]))
    # A rule's value spreads first and keeps its places; the name is not spread over it.
    assert result.count(("b2", "ACCOUNT", "Трейд", False)) == 2
    assert ("b2", "ORGANIZATION", "Медеу Трейд", False) not in result


def test_a_suggestion_under_a_firm_value_is_dropped() -> None:
    firm = entity("ТОО «Медеу Трейд»", DetectionMethod.PATTERN_VALIDATED)
    suggestion = entity("Медеу Трейд", DetectionMethod.NER, suggestion=True)
    assert values(resolve_conflicts([firm, suggestion], DOC)) == [
        ("b1", "ORGANIZATION", "ТОО «Медеу Трейд»", False)
    ]
