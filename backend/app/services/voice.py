"""Voice receptionist over Twilio.

Twilio flow:
  call comes in  -> POST /voice/incoming  (greeting + listen for speech)
  caller speaks  -> POST /voice/respond   (speech-to-text arrives as SpeechResult)
                    -> RAG answer -> ticket -> speak answer, or hand off to a human

Twilio does the speech-to-text and text-to-speech, so no extra keys are needed for the demo.
For a more natural voice, swap <Say> for ElevenLabs/Deepgram via Twilio Media Streams later."""

from xml.sax.saxutils import escape

from app.core import config
from app.services import rag, tickets

VOICE = "Polly.Joanna"  # Amazon Polly neural voice available inside Twilio

_GOODBYE = (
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
)


def _twiml(body: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'


def _say(text: str) -> str:
    return f'<Say voice="{VOICE}">{escape(text)}</Say>'


def _gather(prompt: str) -> str:
    return (
        '<Gather input="speech" action="/voice/respond" method="POST" speechTimeout="auto" '
        f'language="en-US">{_say(prompt)}</Gather>'
        # Reached only if the caller says nothing.
        + _say("I didn't hear anything. Please call back any time. Goodbye.")
    )


def incoming() -> str:
    kb = rag.get_kb()
    greeting = (
        f"Hi, thanks for calling {kb.tenant_name.replace('(demo)', '').strip()}. "
        f"I'm the virtual assistant. How can I help you today?"
    )
    return _twiml(_gather(greeting))


def respond(speech: str, caller: str = "", call_id: str = "") -> str:
    speech = (speech or "").strip()
    if not speech:
        return _twiml(_gather("Sorry, I didn't catch that. Could you say it again?"))

    if speech.lower().strip(" .!") in _GOODBYE:
        return _twiml(_say("Thanks for calling. Have a great day. Goodbye.") + "<Hangup/>")

    answer = rag.get_kb().answer(speech)
    ticket_id = tickets.create_ticket(answer, channel="voice", caller=caller, call_id=call_id)

    if answer.handoff:
        if config.HUMAN_HANDOFF_NUMBER:
            return _twiml(
                _say(f"{answer.answer} Your ticket number is {ticket_id}.")
                + f"<Dial>{escape(config.HUMAN_HANDOFF_NUMBER)}</Dial>"
            )
        return _twiml(
            _say(
                f"{answer.answer} Our team will call you back shortly. "
                f"Your ticket number is {ticket_id}. Goodbye."
            )
            + "<Hangup/>"
        )

    return _twiml(_say(answer.answer) + _gather("Is there anything else I can help you with?"))
