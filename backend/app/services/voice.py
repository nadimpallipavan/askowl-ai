"""Voice receptionist over Twilio, one line per business.

Set the Twilio number's "A call comes in" webhook to:
    https://YOUR-SERVER/voice/<business-slug>/incoming
Twilio handles speech-to-text and text-to-speech.
"""

from xml.sax.saxutils import escape

from sqlalchemy.orm import Session

from app.db.models import Organization
from app.services import rag, tickets

VOICE = "Polly.Joanna"

_GOODBYE = {
    "no",
    "nope",
    "that's all",
    "thats all",
    "nothing",
    "goodbye",
    "bye",
    "no thanks",
    "no thank you",
    "i'm good",
    "im good",
    "that's it",
    "thats it",
    "no that's all",
}


def _twiml(body: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'


def _say(text: str) -> str:
    return f'<Say voice="{VOICE}">{escape(text)}</Say>'


def _gather(slug: str, prompt: str) -> str:
    return (
        f'<Gather input="speech" action="/voice/{escape(slug)}/respond" method="POST" '
        f'speechTimeout="auto" language="en-US">{_say(prompt)}</Gather>'
        + _say("I didn't hear anything. Please call back any time. Goodbye.")
    )


def default_greeting(name: str) -> str:
    return f"Hi, thanks for calling {name}. I'm the virtual assistant. How can I help you today?"


def greeting(org: Organization) -> str:
    return org.greeting or default_greeting(org.name)


def incoming(org: Organization) -> str:
    return _twiml(_gather(org.slug, greeting(org)))


def respond(db: Session, org: Organization, speech: str, caller: str = "", call_id: str = "") -> str:
    speech = (speech or "").strip()
    if not speech:
        return _twiml(_gather(org.slug, "Sorry, I didn't catch that. Could you say it again?"))
    if speech.lower().strip(" .!") in _GOODBYE:
        return _twiml(_say("Thanks for calling. Have a great day. Goodbye.") + "<Hangup/>")

    answer = rag.answer(db, org, speech)
    ticket = tickets.create(db, org, answer, channel="voice", caller=caller, call_id=call_id)

    if answer.handoff:
        if org.handoff_number:
            return _twiml(
                _say(f"{answer.answer} Your ticket number is {ticket.id}.")
                + f"<Dial>{escape(org.handoff_number)}</Dial>"
            )
        return _twiml(
            _say(
                f"{answer.answer} Our team will call you back shortly. "
                f"Your ticket number is {ticket.id}. Goodbye."
            )
            + "<Hangup/>"
        )
    return _twiml(_say(answer.answer) + _gather(org.slug, "Is there anything else I can help you with?"))


def unknown_line() -> str:
    return _twiml(_say("Sorry, this number is not set up yet. Goodbye.") + "<Hangup/>")
