"""Thin LLM client. Uses plain HTTP so there is no SDK lock-in.
Returns None when no provider is configured, and callers fall back to offline mode."""

import httpx

from app.core import config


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
                timeout=30,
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
            timeout=30,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception as exc:  # never crash a live phone call because the LLM failed
        print(f"[llm] call failed, falling back to offline answer: {exc}")
        return None
