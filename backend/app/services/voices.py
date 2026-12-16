"""The assistant's voice on the phone: each business picks an accent and a female or male voice.

Real calls use Amazon Polly voices (Twilio and Telnyx both speak them). The browser test call can't play
Polly, so it uses the closest voice the browser has with the same accent (see testcall.js).
"""

from app.core import config
from app.db.models import Organization

_ROWS = [  # key, label, English voice, Spanish voice (same gender), browser accent, gender
    ("us_female", "American, female", "Polly.Joanna", "Polly.Lupe", "en-US", "f"),
    ("us_male", "American, male", "Polly.Matthew", "Polly.Miguel", "en-US", "m"),
    ("gb_female", "British, female", "Polly.Amy", "Polly.Lupe", "en-GB", "f"),
    ("gb_male", "British, male", "Polly.Brian", "Polly.Miguel", "en-GB", "m"),
    ("in_female", "Indian, female", "Polly.Raveena", "Polly.Lupe", "en-IN", "f"),
    ("au_female", "Australian, female", "Polly.Nicole", "Polly.Lupe", "en-AU", "f"),
    ("au_male", "Australian, male", "Polly.Russell", "Polly.Miguel", "en-AU", "m"),
]
VOICES: dict[str, dict] = {
    k: {"label": label, "en": en, "es": es, "accent": accent, "gender": gender}
    for k, label, en, es, accent, gender in _ROWS
}
DEFAULT = "us_female"


def key(org: Organization | None) -> str:
    k = (org.voice_style or "") if org else ""
    return k if k in VOICES else DEFAULT


def polly(org: Organization | None, lang: str = "en") -> str:
    """The <Say voice="..."> for this business. No choice made: the server's VOICE_NAME settings."""
    if not org or not org.voice_style or org.voice_style not in VOICES:
        return config.VOICE_NAME_ES if lang == "es" else config.VOICE_NAME
    return VOICES[org.voice_style]["es" if lang == "es" else "en"]


def catalog() -> list[dict]:
    return [{"key": k, "label": v["label"], "accent": v["accent"], "gender": v["gender"]} for k, v in VOICES.items()]


def hint(voice_name: str) -> dict:
    """For the browser test call: which accent and gender a Polly voice has."""
    for v in VOICES.values():
        if voice_name in (v["en"], v["es"]):
            return {"accent": "es-US" if voice_name == v["es"] else v["accent"], "gender": v["gender"]}
    return {"accent": "en-US", "gender": "f"}
