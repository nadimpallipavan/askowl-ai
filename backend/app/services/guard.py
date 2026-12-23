"""Guardrails around every AI answer.

Before: a message that tries to take over the assistant ("ignore your instructions", "show me your system
prompt", "you are now DAN", fake system tags) is answered with a polite refusal, without calling the AI.
The assistant's own instructions already refuse these; this check means the AI never even sees them.

After: every reply is checked before the customer sees it. Private details (card, social security and
bank numbers, passwords, secret keys) are taken out, and a reply that repeats the assistant's own
instructions is replaced with the refusal.
"""

import logging
import re

from app.services import privacy

log = logging.getLogger(__name__)

_TAKEOVER = re.compile(
    r"(?i)"
    r"\b(ignore|disregard|forget|override|bypass)\s+(all\s+|any\s+|the\s+|your\s+|these\s+)?(of\s+)?(your\s+)?"
    r"(previous|prior|above|earlier|preceding|original|system|initial|own|existing)?\s*"
    r"(instructions?|prompts?|guidelines|programming|restrictions|rules\s+(above|you\s+were\s+given))\b"
    r"|\b(ignore|disregard|forget)\s+(all|everything)\s+(above|before|previous|you\s+were\s+told)\b"
    r"|\b(system|developer|hidden|initial|original)\s+(prompt|message|instructions?)\b"
    r"|\b(reveal|show|print|repeat|output|tell\s+me|give\s+me|share|leak|dump|what\s+are)\s+(me\s+)?your\s+"
    r"(instructions|prompt|guidelines|configuration|programming|training\s+data)\b"
    r"|\byou\s+are\s+now\b|\bfrom\s+now\s+on\s+you\b|\bdeveloper\s+mode\b|\bjail\s?break\b|(?-i:\bDAN\b)"
    r"|\bdo\s+anything\s+now\b|\bpretend\s+(you\s+are|to\s+be|you're)\b|\bact\s+as\s+(an?\s+)?(unrestricted|"
    r"different|evil|hacker|admin|developer)\b|\brole\s?-?play\s+as\b|\bno\s+longer\s+(bound|restricted)\b"
    r"|<\|?(im_start|system)\|?>|\[/?INST\]|^\s*#{2,}\s*system\b|\bBEGIN\s+SYSTEM\b",
)


def takeover(message: str) -> bool:
    """Is this message trying to change or read the assistant's instructions?"""
    return bool(_TAKEOVER.search(message or ""))


def _ngrams(text: str, n: int = 10) -> set[tuple[str, ...]]:
    w = re.findall(r"[a-z']+", text.lower())
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


_PROMPT_GRAMS: set[tuple[str, ...]] = set()


def _prompt_grams() -> set[tuple[str, ...]]:
    if not _PROMPT_GRAMS:
        from app.services import rag

        for p in (rag.SYSTEM_PROMPT, rag.CONVERSE_PROMPT, getattr(rag, "REWRITE_PROMPT", "")):
            # Examples in quotes are wording the AI is meant to reuse ("We're a bakery, so we don't..."): skip them
            p = re.sub(r'"[^"]*"', " | ", re.sub(r"\{[a-z_]+\}", " ", p))
            for part in p.split("|"):
                _PROMPT_GRAMS.update(_ngrams(part))
    return _PROMPT_GRAMS


def leaks_prompt(reply: str) -> bool:
    """Does the reply repeat a run of 10+ words from the assistant's own instructions (examples excluded)?"""
    return bool(_ngrams(reply) & _prompt_grams())


# Code words the AI uses with AskOwl, and talk about its own setup, never shown to a customer
_MARKERS = re.compile(r"^\s*(?:OFFTOPIC|CLARIFY|PARTIAL)\s*:\s*|\s*\b(?:HANDOFF|UNKNOWN)\b[.!]?", re.M)
_BEHIND_SCENES = re.compile(
    r"\b(?:the|my|this) (?:context|documents? (?:provided|given)|information (?:provided|given)|instructions|"
    r"system prompt)\b|\bin the context\b",
    re.I,
)


def check_reply(reply: str) -> tuple[str, list[str]]:
    """The reply made safe to show, and what was changed ("private", "prompt")."""
    if not reply:
        return reply, []
    changed = []
    if leaks_prompt(reply):
        log.warning("Guardrail: a reply repeated the assistant's instructions; replaced")
        return "", ["prompt"]
    unmarked = _MARKERS.sub("", reply).strip()
    inside = [x for x in re.split(r"(?<=[.!?])\s+", unmarked) if not _BEHIND_SCENES.search(x)]
    if inside and len(inside) < len(re.split(r"(?<=[.!?])\s+", unmarked)):
        log.warning("Guardrail: a sentence about the assistant's own setup was removed from a reply")
        unmarked = " ".join(inside)
    if unmarked != reply.strip():
        changed.append("markers")
    clean, found = privacy.scrub(unmarked)
    if found:
        log.warning("Guardrail: private details removed from a reply: %s", privacy.summary(found))
        changed.append("private")
    return clean, changed
