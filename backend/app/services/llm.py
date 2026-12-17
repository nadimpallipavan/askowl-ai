"""Thin LLM client. Uses plain HTTP so there is no SDK lock-in.
Returns None when no provider is configured, and callers fall back to offline mode."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import httpx

from app.core import config

log = logging.getLogger(__name__)


@dataclass
class _Meter:
    org_id: int
    allowed: bool


# Which business the AI is working for right now (set by for_business), so every call is counted against
# that business and stops at its monthly fair-use cap. Works across threads started with asyncio.to_thread.
_METER: ContextVar[_Meter | None] = ContextVar("ai_meter", default=None)


@contextmanager
def for_business(org, db=None):
    """Count AI use inside this block against `org`, and switch the AI off if its monthly cap is reached
    (callers then fall back to document text, as when no AI is configured)."""
    from app.services import usage

    if not configured():
        yield
        return
    try:
        if db is not None:
            ok = usage.allowed(db, org)
        else:
            from app.db import session as db_session

            with db_session.SessionLocal() as own:  # the cap only needs org.id and its plan
                ok = usage.allowed(own, org)
    except Exception:  # noqa: BLE001 - counting must never break answering
        log.exception("Could not check AI usage")
        ok = True
    token = _METER.set(_Meter(org.id, ok))
    try:
        yield
    finally:
        _METER.reset(token)


def _record(input_tokens: int, output_tokens: int) -> None:
    meter = _METER.get()
    if meter is None:
        return
    try:
        from app.services import usage

        usage.record(meter.org_id, input_tokens, output_tokens)
    except Exception:  # noqa: BLE001
        log.exception("Could not record AI usage")


def configured() -> bool:
    """An AI provider and key are set on the server."""
    if config.LLM_PROVIDER == "anthropic":
        return bool(config.ANTHROPIC_API_KEY)
    if config.LLM_PROVIDER == "openai":
        return bool(config.OPENAI_API_KEY)
    return False


def is_enabled() -> bool:
    """The AI may write right now: configured, and (inside for_business) the business is under its cap."""
    meter = _METER.get()
    return configured() and (meter is None or meter.allowed)


def generate(system: str, user: str, max_tokens: int = 400) -> str | None:
    if not is_enabled():
        return None
    try:
        if config.LLM_PROVIDER == "anthropic":
            r = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": config.ANTHROPIC_API_KEY,
                    "anthropic-version": config.ANTHROPIC_VERSION,
                    "content-type": "application/json",
                },
                json={
                    "model": config.ANTHROPIC_MODEL,
                    "max_tokens": max_tokens,
                    "system": system,
                    "messages": [{"role": "user", "content": user}],
                },
                timeout=config.LLM_TIMEOUT,
            )
            r.raise_for_status()
            data = r.json()
            u = data.get("usage") or {}
            _record(u.get("input_tokens", 0), u.get("output_tokens", 0))
            return "".join(b.get("text", "") for b in data["content"]).strip()

        r = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
            json={
                "model": config.OPENAI_MODEL,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=config.LLM_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        u = data.get("usage") or {}
        _record(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:  # never crash a live phone call because the LLM failed
        log.warning("AI answer failed, using the document text instead: %s", exc)
        return None


def stream(system: str, user: str, max_tokens: int = 400) -> Iterator[str]:
    """The answer as it is written, piece by piece, so a phone call can start speaking the first sentence
    while the rest is still being written. Yields nothing if the AI is off or fails (callers fall back)."""
    if not is_enabled():
        return
    try:
        if config.LLM_PROVIDER == "anthropic":
            req = dict(
                url="https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": config.ANTHROPIC_API_KEY,
                    "anthropic-version": config.ANTHROPIC_VERSION,
                    "content-type": "application/json",
                },
                json={
                    "model": config.ANTHROPIC_MODEL,
                    "max_tokens": max_tokens,
                    "system": system,
                    "messages": [{"role": "user", "content": user}],
                    "stream": True,
                },
            )
        else:
            req = dict(
                url="https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                json={
                    "model": config.OPENAI_MODEL,
                    "max_tokens": max_tokens,
                    "stream": True,
                    "stream_options": {"include_usage": True},
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                },
            )
        tokens = {"in": 0, "out": 0, "started": False}
        try:
            yield from _events(req, tokens)
        finally:  # also when the caller stops early (number check, interruption): those tokens were billed
            if tokens["started"]:
                _record(tokens["in"], tokens["out"])
    except Exception as exc:  # a live call must never crash because the AI failed
        log.warning("AI answer stream failed: %s", exc)


def _events(req: dict, tokens: dict) -> Iterator[str]:
    with httpx.stream("POST", timeout=config.LLM_TIMEOUT, **req) as r:
        r.raise_for_status()
        tokens["started"] = True
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            event = json.loads(data)
            usage = (event.get("message") or {}).get("usage") or event.get("usage") or {}
            tokens["in"] = max(tokens["in"], usage.get("input_tokens", 0) or usage.get("prompt_tokens", 0) or 0)
            tokens["out"] = max(tokens["out"], usage.get("output_tokens", 0) or usage.get("completion_tokens", 0) or 0)
            if event.get("type") == "content_block_delta":  # Anthropic
                piece = event.get("delta", {}).get("text", "")
            elif event.get("type") == "error":
                raise RuntimeError(event.get("error", {}).get("message", "stream error"))
            else:  # OpenAI
                piece = ((event.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
            if piece:
                tokens["chars"] = tokens.get("chars", 0) + len(piece)
                tokens["out"] = max(tokens["out"], tokens["chars"] // 4)  # until the final count arrives
                yield piece
