"""Assemble the Presidio recognizer registry for the configured languages.

Only the engine's own recognizers are registered: Presidio's predefined ones are never
loaded (some of them reach the network, and their coverage is not what we test).
"""

from __future__ import annotations

from collections.abc import Mapping

from presidio_analyzer import EntityRecognizer, RecognizerRegistry

from engine.config import DETECTION_LANGUAGES, EngineSettings
from engine.core.document_ir.models import Language
from engine.recognizers.common.address import AddressRecognizer
from engine.recognizers.common.bic import BicRecognizer
from engine.recognizers.common.date_of_birth import DateOfBirthRecognizer
from engine.recognizers.common.email import EmailRecognizer
from engine.recognizers.common.ip_address import IpRecognizer
from engine.recognizers.common.organization import OrganizationRecognizer
from engine.recognizers.common.payment_card import PaymentCardRecognizer
from engine.recognizers.common.phone import PhoneRecognizer
from engine.recognizers.common.vehicle import (
    VehicleCertificateRecognizer,
    VehiclePlateRecognizer,
    VinRecognizer,
)
from engine.recognizers.english.names import (
    GreetingNameRecognizer,
    LatinSurnameRecognizer,
    MiddleInitialRecognizer,
)
from engine.recognizers.kazakh.bin import KzBinRecognizer
from engine.recognizers.kazakh.iban import KzIbanRecognizer
from engine.recognizers.kazakh.id_documents import KzIdCardRecognizer, KzPassportRecognizer
from engine.recognizers.kazakh.iin import KzIinRecognizer
from engine.recognizers.ner.spacy_ner import SpacyNerRecognizer
from engine.recognizers.russian.bank_account import RuBankAccountRecognizer
from engine.recognizers.russian.inn import RuInnRecognizer
from engine.recognizers.russian.name_initials import NameInitialsRecognizer
from engine.recognizers.russian.ogrn import RuOgrnRecognizer
from engine.recognizers.russian.passport import RuPassportRecognizer
from engine.recognizers.russian.snils import RuSnilsRecognizer

__all__ = ["build_registry"]


def build_registry(
    settings: EngineSettings,
    *,
    spacy_languages: frozenset[Language],
    model_ner: Mapping[Language, EntityRecognizer],
) -> RecognizerRegistry:
    """``model_ner``: the XLM-R recognizer of each language it serves."""
    registry = RecognizerRegistry(supported_languages=[lang.value for lang in DETECTION_LANGUAGES])
    for language in DETECTION_LANGUAGES:
        code = language.value
        recognizers: list[EntityRecognizer] = [
            KzIinRecognizer(code),
            EmailRecognizer(code),
            PhoneRecognizer(code, regions=settings.phone_regions),
            IpRecognizer(code),
            KzBinRecognizer(code),
            KzIbanRecognizer(code),
            PaymentCardRecognizer(code),
            BicRecognizer(code),
            DateOfBirthRecognizer(code),
            AddressRecognizer(code),
            OrganizationRecognizer(code),
            KzIdCardRecognizer(code),
            KzPassportRecognizer(code),
            RuPassportRecognizer(code),
            RuInnRecognizer(code),
            RuSnilsRecognizer(code),
            RuOgrnRecognizer(code),
            RuBankAccountRecognizer(code),
            VehiclePlateRecognizer(code),
            VinRecognizer(code),
            VehicleCertificateRecognizer(code),
        ]
        if language in (Language.RU, Language.KK):
            recognizers.append(NameInitialsRecognizer(code))
        if language is Language.EN:
            recognizers.extend(
                (
                    MiddleInitialRecognizer(code),
                    GreetingNameRecognizer(code),
                    LatinSurnameRecognizer(code),
                )
            )
        if language in spacy_languages:
            recognizers.append(SpacyNerRecognizer(code, settings.spacy_models[language]))
        if language in model_ner:
            recognizers.append(model_ner[language])
        for recognizer in recognizers:
            registry.add_recognizer(recognizer)
    return registry
