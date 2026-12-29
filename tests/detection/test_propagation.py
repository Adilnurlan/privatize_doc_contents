from engine.core.detection.models import DetectedEntity, DetectionMethod
from engine.core.detection.propagation import propagate
from engine.core.document_ir.models import DocumentIR, Language
from engine.core.document_ir.text_builder import build_text_document

TEXT = (
    "Договор подписал Айдар Сейтов.\n\n"
    "Айдар Сейтов обязуется оплатить. Позвоните Айдару.\n\n"
    "Роза — подпись. Цветок роза. Email: A@B.KZ, повтор a@b.kz"
)
DOC = build_text_document(TEXT)


def source(value: str, entity_type: str = "PERSON") -> DetectedEntity:
    block = DOC.blocks[0] if value in DOC.blocks[0].text else DOC.blocks[2]
    start = block.text.index(value)
    return DetectedEntity(
        entity_type=entity_type,
        original_text=value,
        block_id=block.id,
        start=start,
        end=start + len(value),
        score=0.8,
        language=Language.RU,
        location=DOC.location(block.id, start),
        detection_method=DetectionMethod.NER,
        recognizer="spacy:test",
    )


def run(entities: list[DetectedEntity]) -> list[DetectedEntity]:
    return propagate(entities, DOC, lambda _block, _offset: Language.RU)


def test_repetitions_are_added_with_propagated_method() -> None:
    result = run([source("Айдар Сейтов")])
    added = [e for e in result if e.detection_method is DetectionMethod.PROPAGATED]
    assert [(e.block_id, e.original_text) for e in added] == [("b2", "Айдар Сейтов")]
    assert added[0].recognizer == "propagated:spacy:test"
    assert added[0].score == 0.76
    assert DOC.block("b2").text[added[0].start : added[0].end] == "Айдар Сейтов"


def test_word_boundaries_and_case_for_names() -> None:
    result = run([source("Айдар"), source("Роза")])
    added = [(e.block_id, e.original_text) for e in result[2:]]
    # "Айдару" is another word form, not matched; lower-case "роза" is not the name.
    assert added == [("b2", "Айдар")]


def test_emails_are_case_insensitive() -> None:
    result = run([source("A@B.KZ", "EMAIL_ADDRESS")])
    assert [e.original_text for e in result[1:]] == ["a@b.kz"]


def test_short_values_are_not_propagated() -> None:
    entities = [source("Ай")]
    assert run(entities) == entities


def test_name_parts_are_propagated_with_lower_score() -> None:
    text = "Встреча: Айдар Сейтов и Роза.\n\nСейтов выступил. Айдар ушёл. Айдар Сейтов вернулся."
    doc = build_text_document(text)
    block = doc.blocks[0]
    start = block.text.index("Айдар Сейтов")
    name = DetectedEntity(
        entity_type="PERSON",
        original_text="Айдар Сейтов",
        block_id=block.id,
        start=start,
        end=start + 12,
        score=0.8,
        language=Language.RU,
        location=doc.location(block.id, start),
        detection_method=DetectionMethod.NER,
        recognizer="spacy:test",
    )
    result = propagate([name], doc, lambda _b, _o: Language.RU)
    added = sorted((e.original_text, e.recognizer.split(":")[0], e.score) for e in result[1:])
    assert added == [
        ("Айдар", "propagated-part", 0.56),
        ("Айдар Сейтов", "propagated", 0.76),
        ("Сейтов", "propagated-part", 0.56),
    ]


def test_an_address_is_spread_only_with_a_number() -> None:
    text = "Улица: Абая\n\nАбая сказал: ул. Абая, 10.\n\nПовтор: ул. Абая, 10"
    document = build_text_document(text)

    def address(value: str, block: int) -> DetectedEntity:
        start = document.blocks[block].text.index(value)
        return DetectedEntity(
            entity_type="ADDRESS",
            original_text=value,
            block_id=document.blocks[block].id,
            start=start,
            end=start + len(value),
            score=0.85,
            language=Language.RU,
            location=document.location(document.blocks[block].id, start),
            detection_method=DetectionMethod.PATTERN_VALIDATED,
            recognizer="address",
        )

    entities = [address("Абая", 0), address("ул. Абая, 10", 1)]
    result = propagate(entities, document, lambda _block, _offset: Language.RU)
    # A street's name alone (a "Улица" cell) is no address elsewhere: "Абая сказал".
    assert [(e.block_id, e.original_text) for e in result[2:]] == [("b3", "ул. Абая, 10")]


def _person(document: DocumentIR, value: str) -> DetectedEntity:
    block = next(b for b in document.blocks if value in b.text)
    start = block.text.index(value)
    return DetectedEntity(
        entity_type="PERSON",
        original_text=value,
        block_id=block.id,
        start=start,
        end=start + len(value),
        score=0.8,
        language=Language.RU,
        location=document.location(block.id, start),
        detection_method=DetectionMethod.NER,
        recognizer="xlmr:test",
    )


def test_other_forms_of_a_name_are_found() -> None:
    text = (
        "Договор с Сапаровым Ержаном Болатовичем.\n\n"
        "Подпись: Сапаров Е.Б. Акт передан Е. Б. Сапарову.\n\n"
        "Сапаровтың өтініші. Сапаровқа жауап. Ержан Болатович Сапаровтың қолы."
    )
    document = build_text_document(text)
    result = propagate(
        [_person(document, "Сапаровым Ержаном Болатовичем")],
        document,
        lambda _b, _o: Language.RU,
    )
    added = {(e.original_text, e.recognizer.split(":")[0]) for e in result[1:]}
    assert added == {
        ("Ержан Болатович Сапаровтың", "propagated-form"),
        ("Е. Б. Сапарову", "propagated-form"),
        ("Сапаров Е.Б.", "propagated-form"),
        ("Сапаровтың", "propagated-part"),
        ("Сапаровқа", "propagated-part"),
    }
    forms = [e for e in result[1:] if e.recognizer.startswith("propagated-form")]
    assert {e.score for e in forms} == {0.76}


def test_surname_forms_are_only_regular_surnames() -> None:
    # "Ким" declines like a noun; its forms alone are not spread.
    text = "Ким Олег подписал. Киму передали. Киму Олегу ответили."
    document = build_text_document(text)
    result = propagate([_person(document, "Ким Олег")], document, lambda _b, _o: Language.RU)
    assert sorted(e.original_text for e in result[1:]) == ["Киму Олегу"]


def test_a_value_with_other_spaces_is_the_same_value() -> None:
    document = build_text_document("Айдар Сейтов.\n\nПодписал Айдар\u00a0Сейтов и Айдар  Сейтов.")
    result = propagate([_person(document, "Айдар Сейтов")], document, lambda _b, _o: Language.RU)
    assert [e.original_text for e in result[1:]] == ["Айдар\u00a0Сейтов", "Айдар  Сейтов"]
    assert all(e.whole_text is None for e in result)


def test_a_value_over_two_paragraphs_is_its_two_pieces() -> None:
    document = build_text_document("ТОО «Альфа Тест».\n\nСторона: ТОО «Альфа\n\nТест», далее.")
    name = _person(document, "ТОО «Альфа Тест»").model_copy(update={"entity_type": "ORGANIZATION"})
    result = propagate([name], document, lambda _b, _o: Language.RU)
    assert [(e.block_id, e.original_text, e.whole_text) for e in result[1:]] == [
        ("b2", "ТОО «Альфа", "ТОО «Альфа Тест»"),
        ("b3", "Тест»", "ТОО «Альфа Тест»"),
    ]
    assert [e.value for e in result] == ["ТОО «Альфа Тест»"] * 3


def test_a_word_broken_after_a_hyphen_is_the_same_value() -> None:
    document = build_text_document(
        "Иванова-Петрова Анна. Подписала Иванова-\nПетрова Анна, получила Ива-\nнова-Петрова Анна."
    )
    name = _person(document, "Иванова-Петрова Анна")
    # A model tags the pieces of such a name.
    piece = _person(document, "Ива-").model_copy(update={"original_text": "Ива"})
    piece = piece.model_copy(update={"end": piece.end - 1})
    result = propagate([name, piece], document, lambda _b, _o: Language.RU)
    assert sorted((e.original_text, e.value) for e in result) == [
        ("Ива-\nнова-Петрова Анна", "Иванова-Петрова Анна"),
        ("Иванова-\nПетрова Анна", "Иванова-Петрова Анна"),
        ("Иванова-Петрова Анна", "Иванова-Петрова Анна"),
    ]


def test_a_piece_takes_only_what_nothing_else_claims() -> None:
    document = build_text_document(
        "ТОО «Альфа Тест».\n\nСторона: ТОО «Альфа\n\nТест» Омаров.\n\nТест» Омаров."
    )
    name = _person(document, "ТОО «Альфа Тест»").model_copy(update={"entity_type": "ORGANIZATION"})
    other = _person(document, "Тест» Омаров")
    result = propagate([name, other], document, lambda _b, _o: Language.RU)
    assert [(e.block_id, e.original_text, e.whole_text) for e in result[2:]] == [
        ("b4", "Тест» Омаров", None),
        ("b2", "ТОО «Альфа", "ТОО «Альфа Тест»"),
    ]
