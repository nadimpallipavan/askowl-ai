"""Real-time phone calls over the carrier's Conversation Relay (Twilio and Telnyx speak the same messages).

The carrier opens a WebSocket to /voice/<slug>/relay, turns the caller's speech into text and sends it as
"prompt" messages, and speaks whatever text we send back. Because we send each sentence as soon as it is
written (and checked), the caller hears the answer start in about a second instead of waiting for the whole
reply. If the caller talks over the assistant, the carrier stops speaking and sends "interrupt"; we stop
sending the rest of that answer.

The phone logic itself (what to say, tickets, the transcript) lives in voice.py: relay_turn() runs in a
worker thread with its own database session, one caller message at a time.

Messages we handle: setup, prompt (only final ones), dtmf, interrupt, error.
Messages we send: text {token, last, lang}, language {ttsLanguage, transcriptionLanguage}, end {handoffData}.
"""

import asyncio
import contextlib
import json
import logging
import threading

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.db import session as db_session
from app.db.models import Organization
from app.services import voice

log = logging.getLogger(__name__)

LANG = {"en": "en-US", "es": "es-US"}
SETUP_TIMEOUT = 10  # seconds to wait for the carrier's first message


def _org(db, slug: str) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.slug == slug))


def _open(slug: str, call_id: str, key: str) -> list[tuple[str, str]] | None:
    """Check the connection belongs to a live call of this business; return the greeting to speak."""
    with db_session.SessionLocal() as db:
        org = _org(db, slug)
        if org is None or voice.relay_open(db, org, call_id, key) is None:
            return None
        return voice.relay_greeting(org)


def _turn(slug: str, call_id: str, speech: str, digits: str, emit) -> dict | None:
    with db_session.SessionLocal() as db:
        org = _org(db, slug)
        if org is None:
            return {"end": {"action": "hangup"}}
        return voice.relay_turn(db, org, call_id, speech, digits, emit)


def _interrupted(slug: str, call_id: str, heard: str) -> None:
    with db_session.SessionLocal() as db:
        org = _org(db, slug)
        if org is not None:
            voice.relay_interrupted(db, org, call_id, heard)


def _call_details(setup: dict) -> tuple[str, str]:
    """Our own parameters (we put them in the reply that started the relay), so this works the same on
    every carrier whatever they call their call id."""
    params = setup.get("customParameters") or setup.get("custom_parameters") or {}
    return str(params.get("call", "")), str(params.get("key", ""))


async def run(ws: WebSocket, slug: str) -> None:
    await ws.accept()
    try:
        setup = await asyncio.wait_for(ws.receive_json(), SETUP_TIMEOUT)
    except (TimeoutError, WebSocketDisconnect, ValueError):
        with contextlib.suppress(Exception):
            await ws.close(code=1008)
        return
    call_id, key = _call_details(setup if isinstance(setup, dict) else {})
    greeting = await asyncio.to_thread(_open, slug, call_id, key) if setup.get("type") == "setup" else None
    if greeting is None:
        await ws.close(code=1008)  # not a call we started: refuse (no AI spend for strangers)
        return

    loop = asyncio.get_running_loop()
    lock = asyncio.Lock()
    state = {"lang": "en"}

    async def send(message: dict) -> None:
        async with lock:
            await ws.send_text(json.dumps(message))

    async def speak(text: str, lang: str, last: bool) -> None:
        if lang != state["lang"]:  # switch both speaking and listening (Spanish)
            state["lang"] = lang
            await send({"type": "language", "ttsLanguage": LANG[lang], "transcriptionLanguage": LANG[lang]})
        await send({"type": "text", "token": text + " ", "last": last, "lang": LANG[lang]})

    for text, lang in greeting:  # the Spanish offer is spoken in the Spanish voice, then back to English
        await send({"type": "text", "token": text, "last": True, "lang": LANG[lang]})

    queue: asyncio.Queue = asyncio.Queue()
    current = {"cancel": threading.Event()}

    async def worker() -> None:
        while True:
            speech, digits = await queue.get()
            cancel = threading.Event()
            current["cancel"] = cancel
            spoke = []

            def emit(text: str, lang: str, cancel=cancel, spoke=spoke) -> None:  # from the worker thread
                if cancel.is_set() or not text.strip():
                    return
                spoke.append(text)
                asyncio.run_coroutine_threadsafe(speak(text, lang, False), loop).result(timeout=10)

            try:
                result = await asyncio.to_thread(_turn, slug, call_id, speech, digits, emit)
            except Exception:  # noqa: BLE001 - one bad turn must not drop the call
                log.exception("Real-time turn failed")
                result = None
            if spoke and not cancel.is_set():
                await send({"type": "text", "token": "", "last": True})  # end of this answer
            if result and "end" in result:
                await send({"type": "end", "handoffData": json.dumps(result["end"])})
                return

    task = asyncio.create_task(worker())
    try:
        while not task.done():
            receive = asyncio.create_task(ws.receive_json())
            done, _ = await asyncio.wait({receive, task}, return_when=asyncio.FIRST_COMPLETED)
            if receive not in done:
                receive.cancel()
                break
            msg = receive.result()
            kind = msg.get("type") if isinstance(msg, dict) else None
            if kind == "prompt" and msg.get("last", True):
                current["cancel"].set()  # a new question: stop whatever is still being said
                await queue.put((str(msg.get("voicePrompt", ""))[:2000], ""))
            elif kind == "dtmf":
                await queue.put(("", str(msg.get("digit", ""))[:1]))
            elif kind == "interrupt":
                current["cancel"].set()
                heard = str(msg.get("utteranceUntilInterrupt", ""))
                await asyncio.to_thread(_interrupted, slug, call_id, heard)
            elif kind == "error":
                log.warning("Conversation Relay error: %s", str(msg.get("description", ""))[:300])
    except (WebSocketDisconnect, ValueError, RuntimeError):
        pass  # the caller hung up, or the carrier closed the connection
    finally:
        current["cancel"].set()
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
        with contextlib.suppress(Exception):
            await ws.close()
