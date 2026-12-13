"""Optional semantic embeddings (OpenAI). When no key is set, search uses keyword matching instead."""

import httpx

from app.core import config


def is_enabled() -> bool:
    return bool(config.OPENAI_API_KEY)


def embed(texts: list[str]) -> list[list[float]] | None:
    if not is_enabled() or not texts:
        return None
    try:
        out: list[list[float]] = []
        for i in range(0, len(texts), 96):
            r = httpx.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
                json={"model": config.EMBEDDINGS_MODEL, "input": texts[i : i + 96]},
                timeout=60,
            )
            r.raise_for_status()
            out += [d["embedding"] for d in r.json()["data"]]
        return out
    except Exception as exc:
        print(f"[embeddings] failed, falling back to keyword search: {exc}")
        return None
