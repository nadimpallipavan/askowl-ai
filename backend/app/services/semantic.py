"""Meaning-based search that runs on this server: no API key and no cost per question.

Two small open models, run on the processor with ONNX Runtime (via fastembed):
- an embedding model (BAAI/bge-small-en-v1.5, about 65 MB) turns text into a vector of numbers so
  "hygiene visit" can find "cleaning";
- a checker (cross-encoder, ms-marco-MiniLM-L-6-v2, about 80 MB) reads the question and a section
  together and scores how well the section answers it. That score decides answer or hand off,
  because similarity alone can't tell an off-topic question from a reworded one.

If the models can't load (not installed, no memory, SEMANTIC_SEARCH=off), everything falls back to
keyword search, so answering never breaks.
"""

import base64
import logging
import threading

import numpy as np

from app.core import config

log = logging.getLogger(__name__)
_lock = threading.Lock()
_models: dict = {}
_failed: str = ""


def wanted() -> bool:
    return config.SEMANTIC_SEARCH not in ("off", "false", "0", "no")


def _load() -> bool:
    global _failed
    if _models:
        return True
    if _failed or not wanted():
        return False
    with _lock:
        if _models:
            return True
        try:
            from fastembed import TextEmbedding
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            cache = str(config.MODELS_DIR)
            embed = TextEmbedding(config.SEMANTIC_EMBED_MODEL, cache_dir=cache, threads=config.SEMANTIC_THREADS)
            check = TextCrossEncoder(config.SEMANTIC_RERANK_MODEL, cache_dir=cache, threads=config.SEMANTIC_THREADS)
            _models.update(embed=embed, check=check)
            log.info("meaning-based search is on (%s + %s)", config.SEMANTIC_EMBED_MODEL, config.SEMANTIC_RERANK_MODEL)
            return True
        except Exception as e:  # noqa: BLE001 - any failure means "use keywords"
            _failed = f"{type(e).__name__}: {e}"[:300]
            log.warning("meaning-based search is off, using keyword search: %s", _failed)
            return False


def available() -> bool:
    return wanted() and _load()


def status() -> str:
    if not wanted():
        return "off"
    if _models:
        return "on"
    return "unavailable" if _failed else "loading"


def warm_up() -> None:
    """Load the models in the background at start-up, so the first customer doesn't wait."""
    if wanted():
        threading.Thread(target=_load, name="askowl-models", daemon=True).start()


def download() -> None:
    """Fetch the models into MODELS_DIR (run once when building the Docker image)."""
    from fastembed import TextEmbedding
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    TextEmbedding(config.SEMANTIC_EMBED_MODEL, cache_dir=str(config.MODELS_DIR))
    TextCrossEncoder(config.SEMANTIC_RERANK_MODEL, cache_dir=str(config.MODELS_DIR))


def embed_docs(texts: list[str]) -> np.ndarray | None:
    if not texts or not available():
        return None
    return np.asarray(list(_models["embed"].embed(texts, batch_size=32)), dtype=np.float32)


def embed_query(text: str) -> np.ndarray | None:
    if not available():
        return None
    return np.asarray(list(_models["embed"].query_embed([text]))[0], dtype=np.float32)


def check(question: str, passages: list[str]) -> list[float] | None:
    """How well each passage answers the question (higher is better)."""
    if not passages or not available():
        return None
    return [float(s) for s in _models["check"].rerank(question, passages)]


# Vectors are stored on each section as "<model>|<base64 float32>": compact, and a model change is
# detected so old vectors are recalculated instead of mixed.
def pack(vec: np.ndarray) -> str:
    return f"{config.SEMANTIC_EMBED_MODEL}|{base64.b64encode(np.asarray(vec, dtype=np.float32).tobytes()).decode()}"


def unpack(stored: str) -> np.ndarray | None:
    if not stored or "|" not in stored:
        return None
    model, data = stored.split("|", 1)
    if model != config.SEMANTIC_EMBED_MODEL:
        return None
    try:
        return np.frombuffer(base64.b64decode(data), dtype=np.float32)
    except ValueError:
        return None
