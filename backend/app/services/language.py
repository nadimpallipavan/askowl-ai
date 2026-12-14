"""Which language is a customer writing in? English or Spanish, without any model.

Counts common little words ("the", "is", "de", "que", "el") and Spanish-only letters (ñ, ¿, ¡, accents).
Short or mixed messages that don't clearly lean one way count as unknown, and the caller decides
(the visitor's chosen language, or English).
"""

import re

SUPPORTED = ("en", "es")
NAMES = {"en": "English", "es": "Spanish"}

_ES = frozenset(
    "de la que el en los se del las por un una con no para es al lo como más mas pero sus le ya o este "
    "si porque esta entre cuando muy sin sobre también tambien me hasta hay donde quien desde todo nos "
    "durante todos uno les ni contra otros ese eso ante ellos e esto mí antes algunos qué que unos yo otro "
    "otras otra él tanto esa estos mucho quienes nada muchos cual poco ella estar estas algunas algo "
    "nosotros mi mis tú te ti tu tus ellas nosotras vosotros os mío mía tuyo suyo nuestro cuánto cuanto "
    "cuánta cuesta cuestan cómo cuándo dónde puedo puede pueden tienen tiene tengo quiero necesito están "
    "están son hola gracias buenos buenas días dias horario abierto abiertos precio precios cita sábado "
    "sabado domingo lunes martes miércoles jueves viernes ustedes usted aceptan hacen hago".split()
)
_EN = frozenset(
    "the of and to in is it you that was for on are with as at be this have from or by not but what all "
    "were we when your can said there use an each which she do how their if will up other about out many "
    "then them these so some her would make like him into has look two more go see no way could my than "
    "been who its now find long down did get come made may part much does don't i'm hi hello thanks please "
    "cost price open hours do you have accept book appointment".split()
)
# Spanish words that say nothing about the topic (left out of keyword matching, like English "the").
SPANISH_STOP = frozenset(
    "de la que el en los se del las por un una con no para es al lo como más mas pero sus le ya o este si "
    "porque esta entre cuando muy sin sobre también tambien me hasta hay donde quien desde todo nos durante "
    "todos uno les ni contra otros ese eso ante ellos e esto mí antes algunos qué unos yo otro otras otra él "
    "tanto esa estos mucho quienes nada muchos cual poco ella estas algunas algo nosotros mi mis tú te ti tu "
    "tus ellas usted ustedes su cuál cuánto cuanto cuánta cuánta cómo cuándo dónde puedo puede pueden "
    "tienen tiene tengo quiero quisiera necesito hola gracias favor por".split()
)
_WORD = re.compile(r"[a-záéíóúüñ']+")


def detect(text: str) -> str | None:
    """'es', 'en', or None when it isn't clear."""
    text = (text or "").lower()
    words = _WORD.findall(text)
    es = sum(w in _ES for w in words) + 2 * len(re.findall(r"[ñ¿¡]", text)) + len(re.findall(r"[áéíóú]", text))
    en = sum(w in _EN for w in words)
    if es == en or max(es, en) < 1:
        return None
    if es > en:
        return "es"
    return "en"


def pick(text: str, hint: str | None, allowed: list[str]) -> str:
    """The language to answer in: what the text is written in if it's clear, else the visitor's choice, else English."""
    found = detect(text)
    for choice in (found, hint):
        if choice in allowed:
            return choice
    return "en"
