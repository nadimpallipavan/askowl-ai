"""Thin LLM client. Uses plain HTTP so there is no SDK lock-in.
Returns None when no provider is configured, and callers fall back to offline mode."""

import json
import logging
from collections.abc import Iterator

import httpx

from app.core import config

log = logging.getLogger(__name__)


def is_enabled() -> bool:
    if config.LLM_PROVIDER == "anthropic":
        return bool(config.ANTHROPIC_API_KEY)
    if config.LLM_PROVIDER == "openai":
        return bool(config.OPENAI_API_KEY)
    return False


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
            return "".join(b.get("text", "") for b in r.json()["content"]).strip()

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
        return r.json()["choices"][0]["message"]["content"].strip()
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
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                },
            )
        with httpx.stream("POST", timeout=config.LLM_TIMEOUT, **req) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                event = json.loads(data)
                if event.get("type") == "content_block_delta":  # Anthropic
                    piece = event.get("delta", {}).get("text", "")
                elif event.get("type") == "error":
                    raise RuntimeError(event.get("error", {}).get("message", "stream error"))
                else:  # OpenAI
                    piece = ((event.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if piece:
                    yield piece
    except Exception as exc:  # a live call must never crash because the AI failed
        log.warning("AI answer stream failed: %s", exc)
