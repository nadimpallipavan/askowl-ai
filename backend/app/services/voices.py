"""The assistant's voice on the phone: each business picks an accent and a female or male voice.

Real calls use Amazon Polly voices (Twilio and Telnyx both speak them). The browser test call can't play
Polly, so it uses the closest voice the browser has with the same accent (see testcall.js).
"""

from app.core import config
from app.db.models import Organization

_ROWS = [  # key, label, English voice, Spanish voice (same gender), browser accent, gender, real-time voices
    ("us_female", "American, female", "Polly.Joanna", "Polly.Lupe", "en-US", "f", "Joanna-Neural", "Lupe-Neural"),
    ("us_male", "American, male", "Polly.Matthew", "Polly.Miguel", "en-US", "m", "Matthew-Neural", "Pedro-Neural"),
    ("gb_female", "British, female", "Polly.Amy", "Polly.Lupe", "en-GB", "f", "Amy-Neural", "Lupe-Neural"),
    ("gb_male", "British, male", "Polly.Brian", "Polly.Miguel", "en-GB", "m", "Brian-Neural", "Pedro-Neural"),
    ("in_female", "Indian, female", "Polly.Raveena", "Polly.Lupe", "en-IN", "f", "Kajal-Neural", "Lupe-Neural"),
    ("au_female", "Australian, female", "Polly.Nicole", "Polly.Lupe", "en-AU", "f", "Olivia-Neural", "Lupe-Neural"),
    ("au_male", "Australian, male", "Polly.Russell", "Polly.Miguel", "en-AU", "m", "Russell", "Pedro-Neural"),
]
VOICES: dict[str, dict] = {
    k: {"label": label, "en": en, "es": es, "accent": accent, "gender": gender, "rt_en": rt_en, "rt_es": rt_es}
    for k, label, en, es, accent, gender, rt_en, rt_es in _ROWS
}
# Real-time calls speak through the carrier's Conversation Relay, which wants the voice name on its own
# ("Joanna-Neural") on Twilio, and "Polly.Joanna-Neural" on Telnyx.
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


def realtime(org: Organization, lang: str = "en") -> str:
    """The voice for real-time calls (Conversation Relay), in the carrier's format."""
    name = VOICES[key(org)]["rt_es" if lang == "es" else "rt_en"]
    return f"Polly.{name}" if org.voice_provider == "telnyx" else name


def hint_realtime(name: str) -> dict:
    """For the browser test call in real-time mode: accent and gender of a real-time voice."""
    name = name.removeprefix("Polly.")
    for v in VOICES.values():
        if name in (v["rt_en"], v["rt_es"]):
            return {"accent": "es-US" if name == v["rt_es"] else v["accent"], "gender": v["gender"]}
    return {"accent": "en-US", "gender": "f"}
