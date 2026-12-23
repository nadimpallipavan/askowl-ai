"""Voice receptionist, one phone line per business, on Twilio or Telnyx.

Both carriers speak the same XML ("TwiML" on Twilio, "TeXML" on Telnyx), so one code path serves
both. Point the number (Twilio) or TeXML application (Telnyx) at:
    https://YOUR-SERVER/voice/<business-slug>/incoming     (calls)
    https://YOUR-SERVER/voice/<business-slug>/status       (call ended -> minutes counter)
The carrier turns speech into text and our replies into speech.

Costs stay predictable with two limits per business: minutes per calendar month and minutes per
call. Calls are timed by the carrier's "call ended" webhook.
"""

import hashlib
import hmac
import json
import math
import re
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape, quoteattr

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import CallTurn, Organization, VoiceCall
from app.services import calls, i18n, intake, office, plans, privacy, rag, spam, tickets, voices

# After "Anything else?", a reply made only of these words ends the call ("thanks, goodbye", "no that's all").
# Any other word ("no signal on my TV") means it's a real question.
_CLOSING_WORDS = {
    "no",
    "nope",
    "nah",
    "that's",
    "thats",
    "that",
    "is",
    "it",
    "all",
    "nothing",
    "else",
    "goodbye",
    "bye",
    "thanks",
    "thank",
    "you",
    "very",
    "so",
    "much",
    "i'm",
    "im",
    "i",
    "am",
    "good",
    "fine",
    "ok",
    "okay",
    "great",
    "perfect",
    "cool",
    "alright",
    "awesome",
    "have",
    "a",
    "nice",
    "day",
    "cheers",
    "done",
    "we're",
    "were",
    "for",
    "now",
    "yes",
}
_CLOSING_MUST = {"no", "nope", "nah", "nothing", "goodbye", "bye", "thanks", "thank", "cheers", "done", "all", "good"}
# Spanish: "no, gracias", "eso es todo", "nada más, adiós", "muchas gracias, muy amable"
_CLOSING_WORDS_ES = set(
    "no gracias muchas mil eso es todo nada más mas adiós adios chao hasta luego pronto bueno listo perfecto vale "
    "está esta bien muy amable sí si por ahora que tenga buen día dia igualmente usted ok okay".split()
)
_CLOSING_MUST_ES = {"no", "gracias", "todo", "nada", "adiós", "adios", "chao", "listo"}


def is_goodbye(speech: str, lang: str = "en") -> bool:
    if lang == "es":
        words = re.findall(r"[a-záéíóúüñ]+", speech.lower())
        return (
            bool(words) and len(words) <= 12 and set(words) <= _CLOSING_WORDS_ES and bool(set(words) & _CLOSING_MUST_ES)
        )
    words = re.findall(r"[a-z']+", speech.lower().replace("’", "'"))
    return bool(words) and len(words) <= 12 and set(words) <= _CLOSING_WORDS and bool(set(words) & _CLOSING_MUST)


_ENDED = {"completed", "busy", "no-answer", "canceled", "failed"}
_OPEN_CALL_CAP_SECONDS = 60 * 60  # a call whose "ended" webhook never arrives counts at most an hour


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- XML helpers


def _twiml(body: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'


SPEECH_LANGUAGE = {"en": "en-US", "es": "es-US"}


def _say(org: Organization | None, text: str, lang: str = "en") -> str:
    """Speak in the business's chosen voice (Settings → Assistant voice)."""
    voice = voices.polly(org, lang)
    if lang == "es":
        return f'<Say voice={quoteattr(voice)} language="es-US">{escape(text)}</Say>'
    return f"<Say voice={quoteattr(voice)}>{escape(text)}</Say>"


def _speech_extra(org: Organization) -> str:
    return f" transcriptionEngine={quoteattr(config.TELNYX_SPEECH_ENGINE)}" if org.voice_provider == "telnyx" else ""


def _gather(org: Organization, prompt: str, lang: str = "en", offer_spanish: bool = False) -> str:
    action = f"{config.PUBLIC_BASE_URL.rstrip('/')}/voice/{org.slug}/respond" + (
        f"?lang={lang}" if lang != "en" else ""
    )
    inputs = 'input="speech dtmf" numDigits="1"' if offer_spanish else 'input="speech"'
    spoken = _say(org, prompt, lang) + (_say(org, i18n.SPANISH_OFFER, "es") if offer_spanish else "")
    return (
        f'<Gather {inputs} action={quoteattr(action)} method="POST" '
        f'speechTimeout="auto" language="{SPEECH_LANGUAGE[lang]}"{_speech_extra(org)}>{spoken}</Gather>'
        + _say(org, i18n.t(lang, "call_no_input"), lang)
    )


def _transfer_or_hang_up(org: Organization, message: str, lang: str = "en") -> str:
    number = office.transfer_number(org)
    if number:
        return _twiml(_say(org, message, lang) + f"<Dial>{escape(number)}</Dial>")
    return _twiml(_say(org, message + i18n.t(lang, "call_later"), lang) + "<Hangup/>")


def default_greeting(name: str, lang: str = "en") -> str:
    return i18n.t(lang, "call_greeting", name=name)


def greeting(org: Organization, lang: str = "en") -> str:
    if org.greeting:
        return i18n.business_text(org.greeting, lang)
    return default_greeting(org.name, lang)


def spanish_on(org: Organization) -> bool:
    return "es" in i18n.org_languages(org)


# ---------------------------------------------------------------- minutes counter


def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _seconds(call: VoiceCall, now: datetime) -> int:
    """Billable seconds. A call still in progress (or whose "ended" webhook never came) counts
    the time so far, capped so a lost webhook can't inflate the total forever."""
    if call.status != "in_progress":
        return call.duration_seconds
    return max(0, min(int((now - call.started_at).total_seconds()), _OPEN_CALL_CAP_SECONDS))


def _billed_minutes(seconds: int) -> int:
    return math.ceil(seconds / 60) if seconds > 0 else 0  # carriers round each call up to the minute


TEST = "test"  # browser test calls (testcall.py): real call logic, but no minutes and no phone bill


def minutes_this_month(db: Session, org: Organization, now: datetime | None = None) -> int:
    now = now or _now()
    calls = db.scalars(
        select(VoiceCall).where(
            VoiceCall.org_id == org.id, VoiceCall.started_at >= _month_start(now), VoiceCall.provider != TEST
        )
    ).all()
    return sum(_billed_minutes(_seconds(c, now)) for c in calls)


def _find_call(db: Session, org: Organization, call_id: str) -> VoiceCall | None:
    if not call_id:
        return None
    return db.scalar(select(VoiceCall).where(VoiceCall.org_id == org.id, VoiceCall.call_id == call_id))


def usage(db: Session, org: Organization, days: int = 30) -> dict:
    now = _now()
    real = (VoiceCall.org_id == org.id, VoiceCall.provider != TEST)
    month = db.scalars(select(VoiceCall).where(*real, VoiceCall.started_at >= _month_start(now))).all()
    answered = [c for c in month if c.status not in ("blocked", "spam")]
    minutes = sum(_billed_minutes(_seconds(c, now)) for c in month)
    rate = config.VOICE_COST_PER_MINUTE.get(org.voice_provider, 0.0)
    limit = plans.phone_limit(org)

    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    recent = db.scalars(select(VoiceCall).where(*real, VoiceCall.started_at >= start)).all()
    by_day = {(start + timedelta(days=i)).date().isoformat(): 0 for i in range(days)}
    for c in recent:
        key = c.started_at.date().isoformat()
        if key in by_day:
            by_day[key] += _billed_minutes(_seconds(c, now))

    latest = db.scalars(select(VoiceCall).where(*real).order_by(VoiceCall.started_at.desc()).limit(20)).all()
    return {
        "provider": org.voice_provider,
        "cost_per_minute": rate,
        "month_minutes": minutes,
        "month_calls": len(answered),
        "month_blocked": len(month) - len(answered),
        "month_cost": round(minutes * rate, 2),
        "avg_call_minutes": round(minutes / len(answered), 1) if answered else 0,
        "minutes_limit": limit,
        "minutes_included": plans.included_minutes(org),
        "minutes_left": max(0, limit - minutes) if limit else None,
        "max_call_minutes": org.voice_max_call_minutes or 0,
        "series": [{"date": d, "minutes": m} for d, m in by_day.items()],
        "calls": [
            {
                "id": c.id,
                "started_at": c.started_at.isoformat(),
                "caller": c.caller,
                "minutes": _billed_minutes(_seconds(c, now)),
                "seconds": _seconds(c, now),
                "questions": c.turns,
                "status": c.status,
                "provider": c.provider,
            }
            for c in latest
        ],
    }


# ---------------------------------------------------------------- call flow


def incoming(
    db: Session, org: Organization, call_id: str = "", caller: str = "", params: dict | None = None, test: bool = False
) -> str:
    limit = plans.phone_limit(org)
    # Over the month's minutes, or the plan isn't active (trial ended, cancelled): don't answer.
    over = (limit and minutes_this_month(db, org) >= limit) or not plans.paid(org)
    decision = spam.Decision()
    call = _find_call(db, org, call_id) if call_id else None
    if call_id and call is None:
        decision = spam.Decision() if test else spam.check(db, org, caller, params)  # a test call is you
        status = "spam" if decision.action == "block" else "blocked" if over else "in_progress"
        if decision.action == "screen" and not over:
            status = "screening"
        call = VoiceCall(
            org_id=org.id,
            call_id=call_id[:120],
            provider=TEST if test else org.voice_provider,
            caller=caller[:100],
            status=status,
            spam_reason=decision.reason[:300] if decision.action != "allow" else "",
        )
        db.add(call)
        db.commit()
    elif call is None:  # no call id (shouldn't happen with real carriers): still apply the block list
        decision = spam.check(db, org, caller, params)
    if decision.action == "block":
        # Rejected before answering: the caller hears it ring off, and it uses no minutes.
        if call is not None:
            _log(db, call, "event", f"Rejected without answering: {decision.reason}.")
            _end_as_spam(db, org, call, decision.reason)
            call.ended_at = _now()  # never answered: 0 seconds, and the record is finished now
            db.commit()
            calls.finish(db, org, call)
        return _twiml('<Reject reason="rejected"/>')
    if decision.action == "screen" and not over:
        _log(db, call, "event", f"Robot check: {decision.reason}.")
        return _twiml(_screen_gather(org))
    if over:
        msg = i18n.t("en", "call_unavailable", name=org.name)
        _log(db, call, "event", "This month's phone minutes were used up, so the assistant didn't answer.")
        _log_end(db, org, call, msg)
        return _transfer_or_hang_up(org, msg)
    if call and not _has_turns(db, call):
        _log(db, call, "assistant", opening(org) + (f" {i18n.SPANISH_OFFER}" if spanish_on(org) else ""))
    if call is not None and realtime_ready(org, test):
        return _twiml(_relay(org, call.call_id, test))
    return _twiml(_gather(org, opening(org), offer_spanish=spanish_on(org)))


def opening(org: Organization, lang: str = "en") -> str:
    """The greeting, plus "we're closed right now..." after hours."""
    closed = office.closed_message(org, lang)
    return f"{greeting(org, lang)} {closed}" if closed else greeting(org, lang)


# ---------------------------------------------------------------- spam calls
SCREEN_PROMPT = "Thanks for calling {name}. To reach us, please press 1."
SCREEN_PROMPT_ES = "Para continuar, oprima uno."
SALES_GOODBYE = "Sorry, we're not interested. Please remove this number from your list. Goodbye."
SALES_GOODBYE_ES = "No nos interesa, gracias. Por favor, quite este número de su lista. Adiós."


def _screen_gather(org: Organization) -> str:
    action = f"{config.PUBLIC_BASE_URL.rstrip('/')}/voice/{org.slug}/screen"
    spoken = _say(org, SCREEN_PROMPT.format(name=org.name)) + (
        _say(org, SCREEN_PROMPT_ES, "es") if spanish_on(org) else ""
    )
    return (
        f'<Gather input="dtmf" numDigits="1" timeout="6" action={quoteattr(action)} method="POST">{spoken}</Gather>'
        + f'<Redirect method="POST">{escape(action)}</Redirect>'  # nothing pressed: the check failed
    )


def _end_as_spam(db: Session, org: Organization, call: VoiceCall, reason: str) -> None:
    call.status, call.spam_reason = "spam", reason[:300]
    db.commit()


def screen(db: Session, org: Organization, call_id: str, digits: str) -> str:
    """The answer to "press 1": real callers go on to the assistant; anything else ends the call."""
    call = _find_call(db, org, call_id)
    if call is None or call.status != "screening":  # unknown call, or already decided
        return _twiml("<Hangup/>") if call is None or call.status == "spam" else incoming(db, org, call_id)
    if digits.strip() == "1":
        call.status = "in_progress"
        db.commit()
        _log(db, call, "event", "Passed the robot check.")
        return incoming(db, org, call_id)
    why = call.spam_reason or "Suspicious call"
    reason = f"Didn't pass the robot check ({why})"
    _log(db, call, "event", "Didn't press 1, so the call was ended." if not digits else f"Pressed {digits[:3]}, not 1.")
    _end_as_spam(db, org, call, reason)
    if spam.failed_checks(db, org, call.caller) >= spam.AUTO_BLOCK_AFTER and spam.maybe_auto_block(
        db, org, call.caller, "Failed the robot check twice"
    ):
        _log(db, call, "event", "Number blocked automatically after failing the robot check twice.")
    return _twiml(_say(org, "Goodbye.") + "<Hangup/>")


def _log(db: Session, call: VoiceCall | None, speaker: str, text: str, ticket_id=None) -> None:
    """Add a line to the call's transcript."""
    if call is None:
        return
    db.add(CallTurn(call_pk=call.id, org_id=call.org_id, speaker=speaker, text=text[:4000], ticket_id=ticket_id))
    db.commit()


def _has_turns(db: Session, call: VoiceCall) -> bool:
    """Has the assistant said anything yet? (Robot-check notes don't count.)"""
    q = db.query(CallTurn.id).filter(CallTurn.call_pk == call.id, CallTurn.speaker == "assistant")
    return q.first() is not None


def _log_end(db: Session, org: Organization, call: VoiceCall | None, said: str) -> None:
    """What the assistant says when handing over or hanging up, plus a note if it transferred the call."""
    if call is None:
        return
    _log(db, call, "assistant", said)
    number = office.transfer_number(org)
    if number:
        _log(
            db, call, "event", f"Transferred to {number}" + (" (after-hours number)." if office.is_closed(org) else ".")
        )


def _call_lang(org: Organization, call: VoiceCall | None, requested: str = "") -> str:
    """The call's language: Spanish once the caller pressed 2 (kept on the call, and in the reply links)."""
    lang = (call.lang if call else "") or requested or "en"
    return lang if lang in i18n.org_languages(org) else "en"


_SPANISH_WORDS = re.compile(r"^\W*(?:in |en )?(?:espa[nñ]ol|spanish)(?: por favor| please)?\W*$", re.I)


def _says_spanish(speech: str) -> bool:
    """The caller just said "español" (or "Spanish") after the greeting."""
    return bool(_SPANISH_WORDS.match((speech or "").strip()))


def _history(db: Session, call: VoiceCall | None) -> list[tuple[str, str]]:
    """The call so far, for understanding follow-up questions."""
    if call is None:
        return []
    rows = (
        db.query(CallTurn)
        .filter(CallTurn.call_pk == call.id, CallTurn.speaker.in_(("caller", "assistant")))
        .order_by(CallTurn.id.desc())
        .limit(8)
        .all()
    )
    return [("customer" if r.speaker == "caller" else "assistant", r.text) for r in reversed(rows)]


_YES = set("yes yeah yep yup sure ok okay alright please absolutely definitely sí si claro vale bueno".split())
_OFFER_WORDS = re.compile(r"\b(connect|transfer|pass|team|someone|somebody|person|human|agent|equipo|persona)\b", re.I)
_NO_WORDS = set(
    "no nope nah not now thanks thank you that's thats it's its ok okay fine i'm im good gracias está esta bien".split()
)


def _accepts_offer(speech: str) -> bool:
    """After "Would you like me to pass you to our team?": yes, or asks for a person/the team."""
    words = re.findall(r"[a-záéíóúüñ']+", speech.lower())
    return bool(words) and (words[0] in _YES or bool(_OFFER_WORDS.search(speech)) or rag.wants_human(speech))


def _declines_offer(speech: str) -> bool:
    """Just "no" / "no thanks" (but "no thanks, goodbye" ends the call as usual)."""
    words = re.findall(r"[a-záéíóúüñ']+", speech.lower())
    return bool(words) and words[0] in ("no", "nope", "nah") and set(words) <= _NO_WORDS


def _take_offer(db: Session, call: VoiceCall | None) -> int:
    """The ticket of a pending "pass you to our team?" offer (cleared once the caller replies)."""
    if call is None or not call.offer_ticket:
        return 0
    tid, call.offer_ticket = call.offer_ticket, 0
    db.commit()
    return tid


_KEEP_TWO = "for of the at under over than have has need want get buy book only just or and with about".split()
_HEARD_TWO = re.compile(r"\b" + "".join(f"(?<!{w} )" for w in _KEEP_TWO) + r"(two)(\W*)$", re.I)


def heard(speech: str) -> str:
    """Fix what phone speech recognition commonly mishears: "...with DVR two?" means "too" at the end
    of a question ("a table for two" stays as it is)."""
    return _HEARD_TWO.sub(lambda m: "too" + m.group(2), (speech or "").strip())


def respond(
    db: Session, org: Organization, speech: str, caller: str = "", call_id: str = "", digits: str = "", lang: str = ""
) -> str:
    speech = heard(speech) if lang != "es" else speech
    speech = privacy.scrub_message(speech or "")[0]  # a card or SSN read out loud is never stored
    call = _find_call(db, org, call_id)
    asked_spanish = digits.strip() == "2" or _says_spanish(speech)
    if asked_spanish and spanish_on(org) and (call is None or call.lang != "es"):  # "diga español, u oprima el dos"
        if call:
            call.lang = "es"
            db.commit()
        _log(db, call, "event", "The caller chose Spanish.")
        _log(db, call, "assistant", opening(org, "es"))
        return _twiml(_gather(org, opening(org, "es"), "es"))
    lang = _call_lang(org, call, lang)
    if call and org.voice_max_call_minutes:
        if _now() - call.started_at > timedelta(minutes=org.voice_max_call_minutes):
            _log(db, call, "event", f"The call reached its {org.voice_max_call_minutes}-minute limit.")
            msg = i18n.t(lang, "call_time_limit")
            _log_end(db, org, call, msg if office.transfer_number(org) else msg + i18n.t(lang, "call_later"))
            return _transfer_or_hang_up(org, msg, lang)

    speech = (speech or "").strip()
    if not speech:
        _log(db, call, "event", "The caller didn't say anything the phone line could hear.")
        _log(db, call, "assistant", i18n.t(lang, "call_again"))
        return _twiml(_gather(org, i18n.t(lang, "call_again"), lang))
    offered = _take_offer(db, call)
    if offered and _accepts_offer(speech):
        _log(db, call, "caller", speech)
        return _handoff(db, org, call, offered, "", lang)
    if offered and _declines_offer(speech):
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", i18n.t(lang, "call_offer_declined"))
        return _twiml(_gather(org, i18n.t(lang, "call_offer_declined"), lang))
    if is_goodbye(speech, lang):
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", i18n.t(lang, "call_bye"))
        return _twiml(_say(org, i18n.t(lang, "call_bye"), lang) + "<Hangup/>")
    script = spam.is_sales_call(speech) if org.spam_end_sales else ""
    if script and call is not None:  # a sales pitch or robocall: no ticket, no alert
        goodbye = SALES_GOODBYE_ES if lang == "es" else SALES_GOODBYE
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", goodbye)
        _end_as_spam(db, org, call, f"Sales or robocall script: “{script}”")
        if spam.maybe_auto_block(db, org, call.caller, f"Sales or robocall: {script}"[:200]):
            _log(db, call, "event", "Number blocked automatically.")
        return _twiml(_say(org, goodbye, lang) + "<Hangup/>")

    if call:
        call.turns += 1
    answer = rag.answer(db, org, speech, lang, channel="voice", history=_history(db, call))
    channel = "playground" if call and call.provider == TEST else "voice"  # test calls aren't customers
    ticket = tickets.create(db, org, answer, channel=channel, caller=caller, call_id=call_id)  # commits
    _log(db, call, "caller", speech, ticket.id)
    said = answer.answer
    if answer.translated:  # spoken answers don't read out the "translated automatically" note
        said = said.rsplit("\n\n", 1)[0]

    if answer.handoff and call is not None and not rag.wants_human(speech):
        # Not sure: ask before passing the call on, like a person would. The ticket is kept either way,
        # so the team can see the question.
        offer = i18n.t(lang, "call_offer_team")
        call.offer_ticket = ticket.id
        db.commit()
        _log(db, call, "assistant", offer, ticket.id)
        return _twiml(_gather(org, offer, lang))
    if answer.handoff:
        return _handoff(db, org, call, ticket.id, said, lang)
    _log(db, call, "assistant", said, ticket.id)
    if answer.mode.startswith("smalltalk"):  # the reply already asks how it can help
        return _twiml(_gather(org, said, lang))
    _log(db, call, "assistant", i18n.t(lang, "call_more"))
    return _twiml(_say(org, said, lang) + _gather(org, i18n.t(lang, "call_more"), lang))


# ---------------------------------------------------------------- real-time calls (Conversation Relay)
# The carrier still listens and speaks, but the conversation runs over one live connection
# (/voice/<slug>/relay, see relay.py): each sentence is spoken as soon as it's written, and the caller
# can interrupt. Handoffs, intake questions and goodbyes go back to the normal call flow through
# /voice/<slug>/relay-done. If the connection fails, the call carries on in the normal flow.


def realtime_ready(org: Organization, test: bool = False) -> bool:
    """Real-time mode needs the business's switch on and a secure public address (carriers only connect
    to wss://). Browser test calls also work on a local http server."""
    return bool(org.voice_realtime) and (test or config.PUBLIC_BASE_URL.startswith("https://"))


def relay_key(call_id: str) -> str:
    """Only the carrier (who gets this from our own reply) can open the live connection for a call."""
    return hmac.new(config.SECRET_KEY.encode(), f"relay:{call_id}".encode(), hashlib.sha256).hexdigest()[:32]


def relay_url(org: Organization) -> str:
    base = config.PUBLIC_BASE_URL.rstrip("/")
    return ("wss://" + base[8:] if base.startswith("https://") else "ws://" + base.split("://", 1)[-1]) + (
        f"/voice/{org.slug}/relay"
    )


def _relay(org: Organization, call_id: str, test: bool = False) -> str:
    base = config.PUBLIC_BASE_URL.rstrip("/")
    telnyx = org.voice_provider == "telnyx"
    tts = "" if telnyx else ' ttsProvider="Amazon"'
    stt = f" transcriptionProvider={quoteattr(config.TELNYX_SPEECH_ENGINE.lower())}" if telnyx else ""
    spanish = f'<Language code="es-US"{tts} voice={quoteattr(voices.realtime(org, "es"))}/>' if spanish_on(org) else ""
    return (
        f'<Connect action={quoteattr(f"{base}/voice/{org.slug}/relay-done")} method="POST">'
        f'<ConversationRelay url={quoteattr(relay_url(org))} language="en-US"{tts}'
        f" voice={quoteattr(voices.realtime(org, 'en'))}{stt}"
        ' interruptible="any" dtmfDetection="true">'
        f"{spanish}"
        f'<Parameter name="call" value={quoteattr(call_id)}/>'
        f'<Parameter name="key" value={quoteattr(relay_key(call_id))}/>'
        "</ConversationRelay></Connect>"
    )


def relay_open(db: Session, org: Organization, call_id: str, key: str) -> VoiceCall | None:
    """The live connection opened: is it for a real call of this business that's in progress?"""
    if not call_id or not hmac.compare_digest(key or "", relay_key(call_id)):
        return None
    call = _find_call(db, org, call_id)
    return call if call is not None and call.status == "in_progress" else None


def relay_greeting(org: Organization) -> list[tuple[str, str]]:
    """What to say when the connection opens: [(text, language)]. Already in the transcript (incoming)."""
    out = [(opening(org), "en")]
    if spanish_on(org):
        out.append((i18n.SPANISH_OFFER, "es"))
    return out


def _relay_end(call: VoiceCall, action: str, **data) -> dict:
    """End the live part of the call; /relay-done carries on from here (signed, so nobody can fake it)."""
    return {"end": {"action": action, "k": relay_key(call.call_id), **data}}


def relay_turn(db: Session, org: Organization, call_id: str, speech: str, digits: str, emit) -> dict | None:
    """One thing the caller said (or a key they pressed) in a real-time call.

    emit(text, lang) speaks right away. Returns None to keep listening, or {"end": {...}} to hand the call
    back to the normal flow (goodbye, transfer, intake questions)."""
    call = _find_call(db, org, call_id)
    if call is None:
        return {"end": {"action": "hangup"}}
    if call.lang != "es":
        speech = heard(speech)
    speech = privacy.scrub_message(speech or "")[0]  # a card or SSN read out loud is never stored
    if (digits.strip() == "2" or _says_spanish(speech)) and spanish_on(org) and call.lang != "es":
        call.lang = "es"
        db.commit()
        _log(db, call, "event", "The caller chose Spanish.")
        _log(db, call, "assistant", opening(org, "es"))
        emit(opening(org, "es"), "es")
        return None
    lang = _call_lang(org, call)
    if org.voice_max_call_minutes and _now() - call.started_at > timedelta(minutes=org.voice_max_call_minutes):
        _log(db, call, "event", f"The call reached its {org.voice_max_call_minutes}-minute limit.")
        msg = i18n.t(lang, "call_time_limit")
        _log_end(db, org, call, msg if office.transfer_number(org) else msg + i18n.t(lang, "call_later"))
        return _relay_end(call, "limit", lang=lang)

    speech = (speech or "").strip()
    if not speech:
        return None  # a key other than 2, or nothing heard: keep listening
    offered = _take_offer(db, call)
    if offered and _accepts_offer(speech):
        _log(db, call, "caller", speech)
        return _relay_end(call, "intake" if intake.questions(org, "phone") else "handoff", ticket=offered, lang=lang)
    if offered and _declines_offer(speech):
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", i18n.t(lang, "call_offer_declined"))
        emit(i18n.t(lang, "call_offer_declined"), lang)
        return None
    if is_goodbye(speech, lang):
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", i18n.t(lang, "call_bye"))
        return _relay_end(call, "bye", lang=lang)
    script = spam.is_sales_call(speech) if org.spam_end_sales else ""
    if script:
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", SALES_GOODBYE_ES if lang == "es" else SALES_GOODBYE)
        _end_as_spam(db, org, call, f"Sales or robocall script: “{script}”")
        if spam.maybe_auto_block(db, org, call.caller, f"Sales or robocall: {script}"[:200]):
            _log(db, call, "event", "Number blocked automatically.")
        return _relay_end(call, "sales", lang=lang)

    call.turns += 1
    history = _history(db, call)
    answer = rag.answer_stream(
        db, org, speech, lambda text: emit(text, lang), lang, "voice", history, speak_handoff=False
    )
    channel = "playground" if call.provider == TEST else "voice"
    ticket = tickets.create(db, org, answer, channel=channel, caller=call.caller, call_id=call.call_id)
    _log(db, call, "caller", speech, ticket.id)
    said = answer.answer.rsplit("\n\n", 1)[0] if answer.translated else answer.answer
    if answer.handoff and not rag.wants_human(speech):  # not sure: ask before passing the call on
        call.offer_ticket = ticket.id
        db.commit()
        said = i18n.t(lang, "call_offer_team")
        emit(said, lang)
    elif answer.handoff:  # asked for a person: say so, then pass the call on
        emit(said, lang)
    _log(db, call, "assistant", said, ticket.id)
    _log(db, call, "event", f"Reply started in {answer.ms / 1000:.1f} s.")
    if answer.handoff and not call.offer_ticket:
        return _relay_end(call, "intake" if intake.questions(org, "phone") else "handoff", ticket=ticket.id, lang=lang)
    if answer.handoff:
        return None
    if answer.mode.startswith("smalltalk"):  # the reply already asks how it can help
        return None
    _log(db, call, "assistant", i18n.t(lang, "call_more"))
    emit(i18n.t(lang, "call_more"), lang)
    return None


def relay_interrupted(db: Session, org: Organization, call_id: str, heard: str) -> None:
    """The caller started talking while the assistant was speaking (it stops at once)."""
    call = _find_call(db, org, call_id)
    note = f"The caller interrupted after “{heard.strip()[:200]}”." if heard.strip() else "The caller interrupted."
    _log(db, call, "event", note)


def relay_done(db: Session, org: Organization, call_id: str, handoff_data: str, call_status: str = "") -> str:
    """The live part of the call ended. Carry on in the normal call flow."""
    call = _find_call(db, org, call_id)
    try:
        data = json.loads(handoff_data or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict) or not data.get("action") or call is None:
        if call is not None and call.status == "in_progress" and call_status not in _ENDED:
            # The connection dropped (or the carrier couldn't open it): keep helping in the normal way.
            lang = _call_lang(org, call)
            _log(db, call, "event", "Real-time mode stopped, so the call carried on in standard mode.")
            return _twiml(_gather(org, i18n.t(lang, "call_again"), lang))
        return _twiml("<Hangup/>")
    if not hmac.compare_digest(str(data.get("k", "")), relay_key(call.call_id)):
        return _twiml("<Hangup/>")
    lang = _call_lang(org, call, str(data.get("lang", "")))
    action = data["action"]
    if action == "bye":
        return _twiml(_say(org, i18n.t(lang, "call_bye"), lang) + "<Hangup/>")
    if action == "sales":
        return _twiml(_say(org, SALES_GOODBYE_ES if lang == "es" else SALES_GOODBYE, lang) + "<Hangup/>")
    if action == "limit":
        return _transfer_or_hang_up(org, i18n.t(lang, "call_time_limit"), lang)
    ticket_id = int(data.get("ticket") or 0)
    if action == "intake":
        qs = intake.questions(org, "phone")
        if qs and ticket_id:
            n = len(qs)
            how_many = i18n.t(lang, "call_intake_one") if n == 1 else i18n.t(lang, "call_intake_many", n=n)
            intro = i18n.t(lang, "call_intake_intro", lead="", how_many=how_many).strip()
            _log(db, call, "assistant", intro, ticket_id)
            _log(db, call, "assistant", intake.spoken(qs[0], lang))
            return _twiml(_say(org, intro, lang) + _intake_gather(org, ticket_id, 0, qs[0], call, lang=lang))
    if ticket_id:  # the handoff message was already spoken over the live connection
        return _handoff_end(db, org, call, ticket_id, "", lang)
    return _twiml("<Hangup/>")


def _handoff(db: Session, org: Organization, call: VoiceCall | None, ticket_id: int, said: str, lang: str) -> str:
    """Pass the call to the team: the business's questions first (if any), then transfer or call-back."""
    qs = intake.questions(org, "phone")
    if qs:  # ask the business's questions first, so the team has what they need
        n = len(qs)
        how_many = i18n.t(lang, "call_intake_one") if n == 1 else i18n.t(lang, "call_intake_many", n=n)
        intro = i18n.t(lang, "call_intake_intro", lead=said, how_many=how_many).strip()
        _log(db, call, "assistant", intro, ticket_id)
        _log(db, call, "assistant", intake.spoken(qs[0], lang))
        return _twiml(_say(org, intro, lang) + _intake_gather(org, ticket_id, 0, qs[0], call, lang=lang))
    return _handoff_end(db, org, call, ticket_id, said, lang)


def _handoff_end(
    db: Session, org: Organization, call: VoiceCall | None, ticket_id: int, lead: str, lang: str = "en"
) -> str:
    """Transfer to the team (or the after-hours number), or tell the caller when they'll be called back."""
    number = office.transfer_number(org)
    if number:
        said = i18n.t(lang, "call_ticket_transfer", lead=lead, id=ticket_id).strip()
        _log_end(db, org, call, said)
        return _twiml(_say(org, said, lang) + f"<Dial>{escape(number)}</Dial>")
    if office.is_closed(org):
        when = office.when_text(office.status(org)["opens_at"], lang)
        said = i18n.t(lang, "call_ticket_after_hours", lead=lead, id=ticket_id, when=when).strip()
    else:
        said = i18n.t(lang, "call_ticket_callback", lead=lead, id=ticket_id).strip()
    _log(db, call, "assistant", said, ticket_id)
    return _twiml(_say(org, said, lang) + "<Hangup/>")


def _intake_gather(
    org: Organization, ticket_id: int, index: int, q: dict, call, retry: bool = False, lang: str = "en"
) -> str:
    key = tickets.contact_key(ticket_id)
    action = (
        f"{config.PUBLIC_BASE_URL.rstrip('/')}/voice/{org.slug}/intake"
        f"?t={ticket_id}&amp;k={key}&amp;i={index}{'&amp;r=1' if retry else ''}"
        + (f"&amp;lang={lang}" if lang != "en" else "")
    )
    prompt = intake.spoken(q, lang)
    return (
        f'<Gather input="speech" action="{action}" method="POST" speechTimeout="auto" '
        f'language="{SPEECH_LANGUAGE[lang]}"{_speech_extra(org)}>'
        f"{_say(org, prompt, lang)}</Gather>"
        + f'<Redirect method="POST">{action}</Redirect>'  # carriers skip the Gather action when nothing is said
    )


def intake_answer(
    db: Session,
    org: Organization,
    ticket_id: str,
    key: str,
    index: str,
    speech: str,
    call_id: str = "",
    retry: bool = False,
    lang: str = "",
) -> str:
    """The caller answered (or didn't answer) intake question number `index`."""
    import hmac
    import json

    from app.db.models import Ticket

    try:
        tid, i = int(ticket_id), int(index)
    except ValueError:
        return unknown_line()
    t = db.get(Ticket, tid)
    if not t or t.org_id != org.id or not hmac.compare_digest(key or "", tickets.contact_key(tid)):
        return unknown_line()
    qs = intake.questions(org, "phone")
    call = _find_call(db, org, call_id)
    lang = _call_lang(org, call, lang)
    if i >= len(qs):
        return _handoff_end(db, org, call, tid, i18n.t(lang, "call_thanks"), lang)
    q, said = qs[i], (speech or "").strip()
    if said:
        _log(db, call, "caller", said)
        a = intake.match_choice(q, said, lang) if q["kind"] == "choice" else said[:1000]
        items = json.loads(t.intake or "[]")
        items.append({"q": q["label"], "a": a})
        t.intake = json.dumps(items)
        db.commit()
    elif q["required"] and not retry:  # ask a required question once more
        _log(db, call, "event", "No answer heard.")
        return _twiml(
            _say(org, i18n.t(lang, "call_intake_missed"), lang)
            + _intake_gather(org, tid, i, q, call, retry=True, lang=lang)
        )
    else:
        _log(db, call, "event", f"No answer to: {q['label']}")
    if i + 1 < len(qs):
        nxt = qs[i + 1]
        _log(db, call, "assistant", intake.spoken(nxt, lang))
        return _twiml(_intake_gather(org, tid, i + 1, nxt, call, lang=lang))
    if t.intake and t.intake != "[]" and t.channel == "voice":  # not for test calls
        from app.services.tickets import _webhook

        _webhook(db, t, "handoff.updated", "contact")  # the team's systems get the answers
    return _handoff_end(db, org, call, tid, i18n.t(lang, "call_noted"), lang)


def status(db: Session, org: Organization, call_id: str, call_status: str, duration: str = "") -> None:
    """The carrier's "call ended" webhook: store how long the call lasted."""
    call = _find_call(db, org, call_id)
    if call is None or call_status not in _ENDED:
        return
    try:
        seconds = max(0, int(float(duration))) if duration else None
    except ValueError:
        seconds = None
    if seconds is None:  # no duration sent: use our own clock
        seconds = max(0, int((_now() - call.started_at).total_seconds()))
    already_ended = call.ended_at is not None
    call.duration_seconds = seconds
    call.ended_at = _now()
    if call.status == "screening":  # hung up during the robot check
        call.status, call.spam_reason = "spam", f"Hung up at the robot check ({call.spam_reason or 'suspicious'})"
    elif call.status not in ("blocked", "spam"):
        call.status = "completed"
    db.commit()
    if not already_ended:  # carriers can send "ended" more than once
        calls.finish(db, org, call)


def unknown_line() -> str:
    return _twiml(_say(None, "Sorry, this number is not set up yet. Goodbye.") + "<Hangup/>")
