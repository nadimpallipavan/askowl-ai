"""Spanish: language detection, safe translation, Spanish chat answers, booking and phone calls.

The translation models aren't needed: a stand-in translator is used, except in the last test,
which runs the real models when they're installed (as on the server).
"""

import re

import pytest

from app.core import config
from app.services import i18n, language, translate
from tests.conftest import signup

DOC = b"""# Bright Smile Dental

## Prices
A cleaning and checkup costs $120. Teeth whitening is $350 per session.

## Opening hours
We are open Monday to Friday, 8 AM to 6 PM. We are closed on Sundays.

## Parking
Free parking is behind the building, on Oak Street.
"""

DOC_ES = """# Información en español

## Estacionamiento para pacientes
Los pacientes estacionan gratis en el garaje del edificio, segundo piso.
""".encode()

# What the stand-in translator knows (Spanish → English). English → Spanish adds "[es] ".
QUESTIONS = {
    "¿Cuánto cuesta el blanqueamiento de dientes?": "How much does teeth whitening cost?",
    "¿Abren los domingos?": "Are you open on Sundays?",
    "¿Venden coches usados?": "Do you sell used cars?",
    "Quiero hablar con una persona": "I want to talk to a person",
    "¿Dónde estacionan los pacientes?": "Where do patients park?",
}


@pytest.fixture
def fake_translator(monkeypatch):
    calls = []

    def fake(text, src, tgt):
        calls.append((src, tgt, text))
        if src == tgt:
            return text
        if src == "es":
            return QUESTIONS.get(text.strip())
        return "[es] " + text

    monkeypatch.setattr(translate, "translate", fake)
    monkeypatch.setattr(translate, "available", lambda: True)
    monkeypatch.setattr(translate, "installed", lambda: False)
    return calls


def _biz(client, name, email, spanish=True, docs=(("faq.md", DOC),)):
    boss = signup(client, name, email)
    h, slug = boss["headers"], boss["org"]["slug"]
    for filename, data in docs:
        r = client.post("/api/documents", files={"files": (filename, data, "text/markdown")}, headers=h)
        assert r.status_code == 201, r.text
    if spanish:
        r = client.put("/api/settings/languages", json={"spanish": True}, headers=h)
        assert r.status_code == 200, r.text
    return h, slug


# ---------------- pieces that need no models ----------------
def test_detect_language():
    assert language.detect("¿Cuánto cuesta una limpieza?") == "es"
    assert language.detect("Quiero hacer una cita para el sábado") == "es"
    assert language.detect("How much is a cleaning?") == "en"
    assert language.detect("Do you take Delta Dental?") == "en"
    assert language.detect("ok") is None and language.detect("") is None
    assert language.pick("ok", "es", ["en", "es"]) == "es"  # unclear text: the visitor's choice
    assert language.pick("¿Abren hoy?", None, ["en", "es"]) == "es"
    assert language.pick("¿Abren hoy?", None, ["en"]) == "en"  # Spanish off for this business


def test_numbers_and_times_must_survive():
    assert translate.numbers_ok("Whitening is $350.", "El blanqueamiento cuesta 350 dólares.")
    assert translate.numbers_ok("Open 9:00 to 17:30", "Abierto de 9:00 a 17:30")
    assert translate.numbers_ok("Closes at 5 PM", "Cierra a las 17")
    assert not translate.numbers_ok("Whitening is $350.", "El blanqueamiento cuesta 530 dólares.")
    assert not translate.numbers_ok("Cancel 24 hours before, or pay $40.", "Cancele antes o pague $40.")
    assert translate.times_24h("Open 9 AM to 5 PM.") == "Open 9:00 to 17:00."
    assert translate.times_24h("from 8:30 a.m. to 12 p.m. daily") == "from 8:30 to 12:00 daily"
    assert translate.times_24h("We are 24/7") == "We are 24/7"


def test_text_is_split_keeping_lists():
    text = "Prices\n- Cleaning: $120. Includes X-rays.\n- Whitening: $350\n\nCall us."
    parts = translate._pieces(text)  # noqa: SLF001
    assert [s for _, s, _ in parts if s] == [
        "Prices",
        "Cleaning: $120.",
        "Includes X-rays.",
        "Whitening: $350",
        "Call us.",
    ]
    assert "".join(p + s.upper() + e for p, s, e in parts) == text.upper().replace("- ", "- ")


def test_no_models_means_no_translation(monkeypatch):
    monkeypatch.setattr(translate, "installed", lambda: False)
    monkeypatch.setattr(translate.llm, "is_enabled", lambda: False)
    assert translate.translate("Hello", "en", "es") is None
    assert not translate.available()


def test_spanish_needs_translation(client, monkeypatch):
    monkeypatch.setattr(translate, "available", lambda: False)
    boss = signup(client, "No Translation Co", "boss@notranslation.com")
    r = client.put("/api/settings/languages", json={"spanish": True}, headers=boss["headers"])
    assert r.status_code == 400 and "translation" in r.json()["detail"]
    assert client.get("/api/settings/languages", headers=boss["headers"]).json()["active"] == ["en"]


# ---------------- website chat ----------------
def test_spanish_question_gets_translated_answer(client, fake_translator):
    h, slug = _biz(client, "Sonrisa Dental", "boss@sonrisa.com")
    s = client.get("/api/settings/languages", headers=h).json()
    assert s["spanish"] and s["active"] == ["en", "es"]

    a = client.post(f"/api/public/{slug}/ask", json={"question": "¿Cuánto cuesta el blanqueamiento de dientes?"}).json()
    assert a["lang"] == "es" and not a["handoff"] and a["translated"]
    assert a["answer"].startswith("[es] ") and "$350" in a["answer"]
    assert i18n.TRANSLATED_NOTE["es"] in a["answer"]
    t = client.get(f"/api/tickets/{a['ticket_id']}", headers=h).json()
    assert t["lang"] == "es" and t["question_en"] == "How much does teeth whitening cost?"
    assert "$350" in t["answer_en"] and not t["answer_en"].startswith("[es]")

    a = client.post(f"/api/public/{slug}/ask", json={"question": "¿Venden coches usados?"}).json()
    assert a["handoff"] and a["answer"] == i18n.t("es", "handoff") and a["contact_key"]
    a = client.post(f"/api/public/{slug}/ask", json={"question": "Quiero hablar con una persona"}).json()
    assert a["handoff"] and a["answer"] == i18n.t("es", "human")

    a = client.post(f"/api/public/{slug}/ask", json={"question": "How much is teeth whitening?"}).json()
    assert a["lang"] == "en" and "$350" in a["answer"] and not a["answer"].startswith("[es]")
    # Unclear words follow the visitor's chosen language
    a = client.post(f"/api/public/{slug}/ask", json={"question": "Quiero hablar con una persona", "lang": "en"}).json()
    assert a["lang"] == "es"


def test_untranslatable_answer_shows_english_with_a_note(client, fake_translator, monkeypatch):
    h, slug = _biz(client, "Nota Dental", "boss@notadental.com")
    real = translate.translate
    monkeypatch.setattr(translate, "translate", lambda text, s, t: None if s == "en" else real(text, s, t))
    a = client.post(f"/api/public/{slug}/ask", json={"question": "¿Abren los domingos?"}).json()
    assert not a["handoff"] and not a["translated"]
    assert a["answer"].startswith(i18n.ONLY_ENGLISH["es"]) and "closed on Sundays" in a["answer"]


def test_spanish_section_answers_as_written(client, fake_translator):
    h, slug = _biz(client, "Doble Dental", "boss@dobledental.com", docs=(("faq.md", DOC), ("es.md", DOC_ES)))
    a = client.post(f"/api/public/{slug}/ask", json={"question": "¿Dónde estacionan los pacientes?"}).json()
    assert not a["handoff"] and not a["translated"] and "garaje" in a["answer"] and "[es]" not in a["answer"]


def test_spanish_off_answers_in_english(client, fake_translator):
    h, slug = _biz(client, "English Only Dental", "boss@englishonly.com", spanish=False)
    a = client.post(f"/api/public/{slug}/ask", json={"question": "¿Cuánto cuesta el blanqueamiento de dientes?"}).json()
    assert a["lang"] == "en"
    cfg = client.get(f"/api/public/{slug}/config?lang=es").json()
    assert cfg["lang"] == "en" and cfg["languages"] == ["en"]


def test_widget_config_booking_and_forms_in_spanish(client, fake_translator):
    h, slug = _biz(client, "Reserva Dental", "boss@reservadental.com")
    client.put(
        "/api/settings/intake",
        json={"questions": [{"label": "New patient?", "kind": "choice", "options": ["Yes", "No"], "required": True}]},
        headers=h,
    )
    cfg = client.get(f"/api/public/{slug}/config?lang=es").json()
    assert cfg["lang"] == "es" and cfg["languages"] == ["en", "es"] and cfg["greeting"].startswith("¡Hola!")
    q = cfg["intake"][0]
    assert q["label"] == "[es] New patient?" and q["options"] == ["Yes", "No"] and q["option_labels"][0] == "[es] Yes"

    hours = [{"day": d, "start": "09:00", "end": "17:00"} for d in range(7)]
    client.put(
        "/api/booking/settings",
        json={"enabled": True, "timezone": "America/New_York", "hours": hours, "min_notice_hours": 0, "days_ahead": 30},
        headers=h,
    )
    sid = client.post("/api/booking/services", json={"name": "Cleaning", "duration_minutes": 60}, headers=h).json()[
        "id"
    ]
    a = client.post(f"/api/public/{slug}/ask", json={"question": "Quiero hacer una cita"}).json()
    assert a.get("booking") and a["answer"] == i18n.t("es", "book_start")
    services = client.get(f"/api/public/{slug}/booking?lang=es").json()["services"]
    assert services[0]["name"] == "[es] Cleaning"
    days = client.get(f"/api/public/{slug}/slots?service_id={sid}&lang=es").json()
    day = next(d for d in days if d["slots"])
    assert day["label"][:3] in {"lun", "mar", "mié", "jue", "vie", "sáb", "dom"}
    assert re.fullmatch(r"\d\d:\d\d", day["slots"][0]["label"])
    body = {
        "service_id": sid,
        "start": day["slots"][0]["start"],
        "name": "Ana",
        "contact": "ana@example.com",
        "lang": "es",
    }
    r = client.post(f"/api/public/{slug}/appointments", json=body)
    assert r.status_code == 201 and " a las " in r.json()["when"], r.text
    r = client.post(f"/api/public/{slug}/appointments", json=body)
    assert r.status_code == 400 and "horario" in r.json()["detail"]

    a = client.post(f"/api/public/{slug}/ask", json={"question": "¿Venden coches usados?"}).json()
    url = f"/api/public/{slug}/tickets/{a['ticket_id']}/contact?lang=es"
    r = client.post(url, json={"key": a["contact_key"], "name": "Ana", "contact": "not sure", "answers": {}})
    assert r.status_code == 400 and r.json()["detail"] == i18n.error(
        "es", "Please enter an email address or a phone number."
    )
    r = client.post(url, json={"key": a["contact_key"], "name": "Ana", "contact": "ana@example.com", "answers": {}})
    assert r.status_code == 400 and r.json()["detail"].startswith("Por favor responda")


def test_spanish_confirmation_email(client, fake_translator):
    from app.db.models import Appointment
    from app.db.session import SessionLocal
    from app.services import booking

    with SessionLocal() as db:
        a = db.query(Appointment).filter(Appointment.lang == "es").first()
        assert a is not None
        org = db.get(__import__("app.db.models", fromlist=["Organization"]).Organization, a.org_id)
        when = booking.when_text(a, org, "es")
        assert " a las " in when and any(m in when for m in i18n.TEXT["es"]["months"])


# ---------------- phone ----------------
def _says(xml: str) -> list[str]:
    return re.findall(r"<Say[^>]*>([^<]*)</Say>", xml)


def test_phone_press_two_for_spanish(client, fake_translator):
    h, slug = _biz(client, "Llamada Dental", "boss@llamadadental.com")
    x = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-es-a", "From": "+15550100"}).text
    assert i18n.SPANISH_OFFER in x and 'input="speech dtmf"' in x and 'numDigits="1"' in x
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-es-a", "Digits": "2"}).text
    assert "Hola, gracias por llamar a Llamada Dental" in x and 'language="es-US"' in x
    assert config.VOICE_NAME_ES in x and "respond?lang=es" in x
    x = client.post(
        f"/voice/{slug}/respond?lang=es",
        data={"CallSid": "CA-es-a", "SpeechResult": "¿Cuánto cuesta el blanqueamiento de dientes?"},
    ).text
    said = _says(x)
    assert "$350" in said[0] and i18n.TRANSLATED_NOTE["es"] not in said[0]  # the note isn't read out
    assert said[1] == i18n.t("es", "call_more")
    x = client.post(
        f"/voice/{slug}/respond?lang=es", data={"CallSid": "CA-es-a", "SpeechResult": "No, gracias, eso es todo"}
    ).text
    assert _says(x) == [i18n.t("es", "call_bye")] and "<Hangup/>" in x
    calls = client.get("/api/calls", headers=h).json()
    calls = calls if isinstance(calls, list) else calls.get("calls", [])
    assert calls[0]["lang"] == "es"


def test_phone_without_spanish_has_no_offer(client, fake_translator):
    h, slug = _biz(client, "Solo Ingles Dental", "boss@soloingles.com", spanish=False)
    x = client.post(f"/voice/{slug}/incoming", data={"CallSid": "CA-en-a", "From": "+15550002000"}).text
    assert i18n.SPANISH_OFFER not in x and 'input="speech"' in x
    x = client.post(f"/voice/{slug}/respond", data={"CallSid": "CA-en-a", "Digits": "2"}).text
    assert 'language="en-US"' in x  # pressing 2 does nothing special


def test_spanish_goodbyes():
    from app.services.voice import is_goodbye

    assert is_goodbye("No, gracias, eso es todo", "es")
    assert is_goodbye("Muchas gracias, adiós", "es")
    assert not is_goodbye("No tengo señal en el televisor", "es")
    assert not is_goodbye("gracias", "en")


# ---------------- the real models (only where they're installed) ----------------
@pytest.mark.skipif(not translate.installed(), reason="translation models not installed")
def test_real_translation():
    out = translate.translate("Teeth whitening is $350 per session. We open at 9 AM.", "en", "es")
    assert out and "350" in out and "9:00" in out
    assert "whitening" in translate.translate("¿Cuánto cuesta el blanqueamiento de dientes?", "es", "en").lower()


def test_spanish_gets_the_full_english_logic(client, fake_translator, monkeypatch):
    """A greeting in front, or a question the English side answers with its newer rules (buying intent,
    unclear messages), still gets a real answer in Spanish instead of going to the team."""
    QUESTIONS.update({"hola, ¿cuánto cuesta el blanqueamiento?": "Hello, how much does teeth whitening cost?",
                      "ayuda": "help"})  # fmt: skip
    h, slug = _biz(client, "Sol Dental", "dueno@soldental-es.com")
    a = client.post(f"/api/public/{slug}/ask", json={"question": "hola, ¿cuánto cuesta el blanqueamiento?",
                                                       "lang": "es"}).json()  # fmt: skip
    assert not a["handoff"] and "350" in a["answer"]
    a = client.post(f"/api/public/{slug}/ask", json={"question": "ayuda", "lang": "es"}).json()
    assert not a["handoff"] and a["answer"]
