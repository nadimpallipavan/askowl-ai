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


def _record(input_tokens: int, output_tokens: int, factor: float = 1.0) -> None:
    meter = _METER.get()
    if meter is None:
        return
    try:
        from app.services import usage

        usage.record(meter.org_id, round(input_tokens * factor), round(output_tokens * factor))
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


def smart_available() -> bool:
    return config.LLM_PROVIDER == "anthropic" and config.SMART_ROUTING and bool(config.ANTHROPIC_SMART_MODEL)


def generate(system: str, user: str, max_tokens: int = 400, smart: bool = False, cache: bool = False) -> str | None:
    """smart=True uses the stronger model for a hard question (when smart routing is on). cache=True asks
    Anthropic to cache the system text (used for a business's whole knowledge)."""
    if not is_enabled():
        return None
    use_smart = smart and smart_available()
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
                    "model": config.ANTHROPIC_SMART_MODEL if use_smart else config.ANTHROPIC_MODEL,
                    "max_tokens": max_tokens,
                    # cache=True: the long, unchanging part (a business's whole knowledge) is cached by
                    # Anthropic for a few minutes, so the next questions cost a fraction and answer faster
                    "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}] if cache
                    else system,
                    "messages": [{"role": "user", "content": user}],
                },
                timeout=config.LLM_TIMEOUT * (2 if use_smart else 1),
            )
            r.raise_for_status()
            data = r.json()
            u = data.get("usage") or {}
            # Cached reads cost a tenth of normal input, writing the cache a quarter more (Anthropic pricing)
            billed_in = (u.get("input_tokens", 0) + 1.25 * u.get("cache_creation_input_tokens", 0)
                         + 0.1 * u.get("cache_read_input_tokens", 0))  # fmt: skip
            _record(round(billed_in), u.get("output_tokens", 0), config.SMART_COST_FACTOR if use_smart else 1.0)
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


def tool_turn(system: str, messages: list, tools: list, max_tokens: int = 500) -> list | None:
    """One turn of the AI with tools (Claude only): the reply's content blocks (text and tool_use), or None
    if the AI is off or failed. Used by tools.py for connected tools."""
    if not is_enabled() or config.LLM_PROVIDER != "anthropic":
        return None
    try:
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": config.ANTHROPIC_API_KEY,
                "anthropic-version": config.ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json={"model": config.ANTHROPIC_MODEL, "max_tokens": max_tokens, "system": system,
                  "messages": messages, "tools": tools},  # fmt: skip
            timeout=config.LLM_TIMEOUT * 2,
        )
        r.raise_for_status()
        data = r.json()
        u = data.get("usage") or {}
        _record(u.get("input_tokens", 0), u.get("output_tokens", 0))
        return data.get("content") or []
    except Exception as exc:  # noqa: BLE001 - a tool turn failing just means the team answers
        log.warning("AI tool turn failed: %s", exc)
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
