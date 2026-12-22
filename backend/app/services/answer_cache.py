"""Answer cache: the same question to the same business gets the same answer instantly, at no AI cost.

Only safe answers are kept: written from the business's documents (not small talk, opening hours, live
tool results or anything handed to the team), for a question that stands on its own (no "and that one?").
The key includes the business's knowledge-base version, so any document change (upload, edit, delete,
team-only switch) starts fresh. Entries expire after ANSWER_CACHE_SECONDS. Kept in memory per server
process, so it needs no extra service.
"""

import re
import threading
import time
from collections import OrderedDict

from app.core import config

_MAX = 5000
_lock = threading.Lock()
_store: "OrderedDict[tuple, tuple[float, object]]" = OrderedDict()
_stats = {"hits": 0, "misses": 0}

_SKIP_MODES = ("smalltalk", "hours", "complaint", "guardrail", "tool", "booking", "partial")
_FILLER = re.compile(r"^(hi|hello|hey|ok|okay|please|so|um|uh|and)\b[\s,]*|\b(please|thanks|thank you)\W*$", re.I)


def normalize(question: str) -> str:
    q = re.sub(r"[^\w\s$%.-]", " ", question.lower())
    q = re.sub(r"\s+", " ", q).strip(" .")
    for _ in range(2):
        q = _FILLER.sub("", q).strip(" ,.")
    return q


def _key(org, question: str, lang: str, channel: str) -> tuple:
    return (org.id, org.kb_version, lang, channel, normalize(question))


def enabled() -> bool:
    return config.ANSWER_CACHE_SECONDS > 0


def get(org, question: str, lang: str, channel: str):
    if not enabled():
        return None
    k = _key(org, question, lang, channel)
    with _lock:
        item = _store.get(k)
        if item and time.monotonic() - item[0] < config.ANSWER_CACHE_SECONDS:
            _store.move_to_end(k)
            _stats["hits"] += 1
            return item[1]
        if item:
            del _store[k]
        _stats["misses"] += 1
    return None


def cacheable(answer) -> bool:
    return (
        not answer.handoff
        and bool(answer.answer)
        and bool(answer.sources)
        and not any(m in (answer.mode or "") for m in _SKIP_MODES)
    )


def put(org, question: str, lang: str, channel: str, answer) -> None:
    if not enabled() or not cacheable(answer) or len(normalize(question)) < 3:
        return
    with _lock:
        _store[_key(org, question, lang, channel)] = (time.monotonic(), answer)
        while len(_store) > _MAX:
            _store.popitem(last=False)


def stats() -> dict:
    with _lock:
        return dict(_stats, size=len(_store))


def clear() -> None:
    with _lock:
        _store.clear()
        _stats.update(hits=0, misses=0)
