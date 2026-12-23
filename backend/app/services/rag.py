"""RAG brain, per business.

Each organization has its own index built from its own chunks in the database, so one
business can never retrieve another's documents. The index is cached and rebuilt when
the org's documents change (Organization.kb_version).

Search ("hybrid", the default when the local models are available, see services/semantic.py):
  sections are found by meaning and by keywords; a checker model scores how well each candidate
  answers the question. A strong checker score answers from that section; otherwise the keyword
  rule (similarity + word coverage) may answer; otherwise the question goes to a person.
  Fallbacks: OpenAI embeddings ("semantic", with OPENAI_API_KEY) or keywords only ("keyword").
Answer: LLM grounded in the retrieved sections when a key is set, otherwise the best sentences.
Handoff: caller asks for a person / sounds upset, or no section is a confident match.
"""

import difflib
import json
import logging
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass, field, replace

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Chunk, Organization
from app.services import embeddings, i18n, language, llm, office, semantic, smalltalk, translate

# Worded so they're true whether or not someone from the team is free right now.
HANDOFF_MESSAGE = "I'm not completely sure about that one, so I'll pass it to our team so the right person can help."
HUMAN_REQUEST_MESSAGE = "Of course. I'll let our team know you'd like to talk to a person."
EMPTY_KB_MESSAGE = "I don't have any information loaded yet, so I'll pass this to our team."

_PEOPLE = (
    r"(someone|somebody|anyone|a (real |live |actual )?(person|human)|(a )?staff( member)?|an? (employee|team member)"
    r"|(your|the) (team|staff|owner|office|front desk)|someone (from|on|in) (your|the) (team|staff|office)"
    r"|customer (service|support)|support|a member of (your|the) team)"
)
_HUMAN_PATTERNS = re.compile(
    r"\b(human|real person|live person|agent|representative|operator|manager|supervisor"
    r"|speak to (someone|somebody|a person)|talk to (someone|somebody|a person)"
    r"|(need|want|get|reach) (a|an|to (talk|speak) (to|with) a) (person|human|someone|somebody))\b"
    # "connect me to a person", "put me through to your team", "can I chat with someone from the team"
    r"|\b(speak|talk|chat|connect|transfer|put|pass|get|send)( me)?"
    r"( (to|with|through to|over to|in touch with|through))? " + _PEOPLE + r"\b"
    r"|\bis (there|anyone|somebody|someone) (a |any )?(person|human|real person|one) (there|available|around)\b"
    # "can you call me", "please call me back", "give me a call", "can someone ring me"
    r"|\b(call|ring|phone) me( back)?\b|\bgive me a (call|ring)\b|\b(can|could) (someone|somebody|anyone) call\b"
    r"|\b(angry|furious|ridiculous|unacceptable|lawyer|sue)\b"
    # Spanish: "una persona", "un agente", "hablar con alguien", "gerente", "abogado", "demandar"
    r"|\b(una persona|persona real|un agente|representante|operador(a)?|hablar con (alguien|una persona|el equipo)"
    r"|comunicarme con (alguien|una persona|el equipo)|gerente|supervisor(a)?|abogado|demandar|inaceptable"
    r"|furioso|furiosa)\b",
    re.I,
)

_COMPLAINT = re.compile(
    r"\b(disappoint\w*|damaged|broken|wrong (order|item|cake|size|food)|never (arrived|came|showed)|late (again)?"
    r"|refund|complain\w*|complaint|terrible|awful|horrible|worst|rude|useless|ridiculous|unacceptable"
    r"|not happy|unhappy|poor service|bad service|angry|furious|upset|scam|rip[- ]?off"
    r"|nobody (answered|called|replied|got back)|no one (answered|called|replied|got back)"
    r"|decepcionad[oa]|da[ñn]ad[oa]|reembolso|queja|terrible|p[ée]simo|enojad[oa]|molest[oa])\b",
    re.I,
)


def complaint(text: str) -> bool:
    """An unhappy customer: they get an apology and a person, never a lookup or a document answer."""
    return bool(_COMPLAINT.search(text or ""))


_HANDOFF_MARK = re.compile(r"\s*\bHANDOFF\b[.!]?\s*$")
_UNKNOWN_ANYWHERE = re.compile(r"\bUNKNOWN\b")


def _clean(text: str) -> tuple[str, str]:
    """("unknown" | "partial" | "answer", text without the markers). UNKNOWN anywhere means unknown:
    the code word must never reach a customer."""
    if _UNKNOWN_ANYWHERE.search(text):
        return "unknown", ""
    if _HANDOFF_MARK.search(text) or re.search(r"\bHANDOFF\b", text):
        return "partial", re.sub(r"\s*\bHANDOFF\b[.!]?", "", text).strip()
    return "answer", text


SYSTEM_PROMPT = """You are the receptionist for {org_name}, answering a customer.
Use ONLY facts from the CONTEXT (the business's own documents). Never guess or add prices, times, policies,
phone numbers or promises that are not written there. If the CONTEXT does not answer the question, reply with
exactly: UNKNOWN
If they ask to talk to a person or the team, reply with exactly: UNKNOWN (never say you can't connect them).
If the CONTEXT only partly answers (for example they want something specific that the documents don't confirm,
like an order for a date, a flavour or a number of people), share the facts that help in one or two sentences,
then write HANDOFF on its own last line (the team is told and confirms the rest). Use UNKNOWN only when nothing
in the CONTEXT helps.
Sound like a friendly, capable person at the front desk:
- Start with the answer itself, in plain words. No warm-up like "Great question", "Thanks for asking",
  "Thanks for your interest" or "Absolutely!".
- Then add only what helps them act: the one detail they'll need next (a price, a time, where to tap).
- If the customer is upset or has a problem, first acknowledge it in a few words, then say what happens next.
- Don't repeat what was already said in the conversation. Don't end with "Is there anything else?".
- Don't mention "the context", documents or that you are an AI unless asked."""

STYLE = {
    "voice": """This answer will be SPOKEN on a phone call. One to three short sentences, about 50 words at most.
No lists, bullet points, headings, links, emojis or symbols like * or #. Say amounts naturally
("$29.99 a month"). Don't read out web addresses or long codes unless the caller asked for them.""",
    "chat": """This answer appears in a website chat. Keep it short: two to four sentences. When you give steps
or three or more options, put each on its own line starting with "- " (or "1." for steps), with one short line
before the list. Plain text, no bold, headings or markdown tables.
You can't check, hold or book times yourself: never ask the customer for a day or time to book. If they want
an appointment, tell them to tap "Book a time" at the top of this chat.""",
}

TONE = {
    "friendly": "Tone: warm and friendly, like a helpful receptionist who's glad they asked. Everyday words.",
    "professional": "Tone: polite, calm and professional. No exclamation marks, no emoji, no small talk.",
    "short": "Tone: as brief as possible: one or two short sentences with only what they asked for.",
}


def _tone(org: Organization) -> str:
    return "\n" + TONE.get(org.ai_tone or "friendly", TONE["friendly"])


REWRITE_PROMPT = """Rewrite the customer's last message as one standalone question that makes sense without the
conversation, keeping their language and every detail (names, products, dates). If it already stands alone,
return it unchanged. Reply with the question only."""

_NUM = re.compile(r"\d+(?:[.,:]\d+)*")

log = logging.getLogger(__name__)


def _numbers(text: str) -> set[str]:
    """Numbers as written, normalised: "$1,299.00" → {"1299", "1299.00"}; "9:30" stays "9:30"."""
    out = set()
    for n in _NUM.findall(text or ""):
        n = n.replace(",", "")
        out.add(n)
        if "." in n:
            whole, frac = n.split(".", 1)
            if set(frac) == {"0"}:
                out.add(whole)
    return out


def grounded(answer: str, context: str, question: str = "") -> bool:
    """Every number in a written answer must appear in the documents (or the question). Stops made-up
    prices, times and phone numbers; the plain document text is used instead."""
    allowed = _numbers(context) | _numbers(question)
    allowed |= {n.split(".")[0] for n in allowed}
    spoken = {"1", "2", "3", "4", "5"}  # "one or two", "three steps": small counting words are fine
    return all(n in allowed or n.split(".")[0] in allowed or n in spoken for n in _numbers(answer))


def _history_text(history: list[tuple[str, str]] | None) -> str:
    lines = [f"{'Customer' if who == 'customer' else 'Receptionist'}: {text.strip()}" for who, text in history or []]
    return "\n".join(lines[-6:])


_FOLLOW_UP = re.compile(
    r"\b(it|its|it's|that|this|those|these|they|them|their|there|one|ones|he|she|him|her|too|also|either|"
    r"same|else|instead|what about|how about|and the|eso|esto|ese|esa|esos|esas|ellos|ellas|también|"
    r"lo|la|los|las|y el|y la|qué tal)\b",
    re.I,
)


def needs_rewrite(question: str) -> bool:
    """Only questions that lean on the conversation ("Does it come with DVR too?") need rewriting; a
    question that already stands alone skips that extra AI call, so the answer comes back sooner."""
    return len(question.split()) <= 3 or bool(_FOLLOW_UP.search(question))


def standalone(question: str, history: list[tuple[str, str]] | None) -> str:
    """Follow-ups ("Is it on DVR too?") become full questions before searching, using the conversation."""
    if not history or not llm.is_enabled() or not needs_rewrite(question):
        return question
    out = llm.generate(
        REWRITE_PROMPT, f"CONVERSATION:\n{_history_text(history)}\n\nLAST MESSAGE: {question}", max_tokens=80
    )
    out = (out or "").strip().strip('"')
    return out if 3 <= len(out) <= 400 else question


def _prompt(org: Organization, context: str, question: str, channel: str, history, lang_name: str = ""):
    system = SYSTEM_PROMPT.format(org_name=org.name) + "\n\n" + STYLE.get(channel, STYLE["chat"]) + _tone(org)
    if lang_name:
        system += f"\nAlways reply in {lang_name}."
    convo = _history_text(history)
    user = (f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else "") + f"CONTEXT:\n{context}\n\nQUESTION: {question}"
    return system, user, (220 if channel == "voice" else 350)


def _spoken(text: str) -> str:
    """For the phone: no list markers or formatting symbols, one line."""
    lines = [re.sub(r"^\s*(?:[-•*]|\d+[.)])\s+", "", ln) for ln in text.splitlines()]
    return re.sub(r"[*#_`>|]+", "", " ".join(ln.strip() for ln in lines if ln.strip())).strip()


_HARD = re.compile(
    r"\b(compare|comparison|difference|differ|versus|vs\.?|which (?:one|is|would|should)|better|cheaper|"
    r"what if|in case|depends|either|both|as well as|and also|instead of|rather than|combine|together with|"
    r"how many .* (?:if|for)|total|altogether|recommend|suit|best for|explain why|why (?:is|do|does|can't))\b",
    re.I,
)


def hard(question: str) -> bool:
    """A question that needs more thinking than a lookup: several parts, a comparison, a 'what if', a
    recommendation, or a long message. These go to the stronger model when smart routing is on."""
    q = question.strip()
    return len(q.split()) >= 22 or q.count("?") >= 2 or bool(_HARD.search(q))


_FILLER_OPENER = re.compile(
    r"^(?:(?:great|good|excellent|wonderful|fantastic) (?:question|news)|thanks? (?:you )?(?:so much )?for "
    r"(?:asking|reaching out|your (?:interest|question|message))(?: in [^.!,]{1,40})?|absolutely|certainly|of course|"
    r"sure thing|happy to help|i'?d be (?:happy|glad) to help|great)[!.,]*\s+",
    re.I,
)


def polish(text: str) -> str:
    """Remove a warm-up opener ("Great question! ", "Thanks for your interest in X! ") so the answer comes
    first, and tidy spacing. Never changes the facts."""
    out = text.strip()
    for _ in range(2):
        new = _FILLER_OPENER.sub("", out, count=1)
        if new == out or len(new) < 12:
            break
        out = new[:1].upper() + new[1:]
    return re.sub(r"[ \t]+\n", "\n", out)


def _write(org: Organization, context: str, question: str, channel: str, history, lang_name: str = "") -> str | None:
    """A natural answer written from the documents, or None (no AI configured, failed, or a made-up number).
    Hard questions use the stronger model; if the fast model can't answer from relevant documents, the
    stronger model gets one more try before the question goes to the team (not on calls: too slow)."""
    system, user, max_tokens = _prompt(org, context, question, channel, history, lang_name)
    smart = channel != "voice" and hard(question)
    text = llm.generate(system, user, max_tokens=max_tokens + (120 if smart else 0), smart=smart)
    if text is None:
        return None
    kind, text = _clean(text.strip())
    if kind == "unknown" and not smart and channel != "voice" and llm.smart_available() and context.strip():
        again = llm.generate(system, user, max_tokens=max_tokens, smart=True)
        if again:
            kind, text = _clean(again.strip())
    if kind == "unknown" or not text:
        return "UNKNOWN"
    text = polish(text)
    if channel == "voice":
        text = _spoken(text)
    if not grounded(text, context, question):
        log.warning("AI answer had a number not in the documents; using the document text instead")
        return None
    return ("PARTIAL:" + text) if kind == "partial" else text


CONVERSE_PROMPT = """You are {org_name}'s virtual assistant (an AI), talking with a customer like a friendly,
capable receptionist. Their message wasn't a clear match for one section of the business information, so
think about what they actually want.

- If the CONTEXT answers what they asked, answer from it, using only facts written there.
- If they ask about you ("tell me about yourself", "what do you do"), say you're {org_name}'s virtual
  assistant: you answer questions about {org_name} and can pass them to the team whenever they want a person.
  If the CONTEXT says what {org_name} does, you may give a one-sentence summary of it.
- If it's small talk or a quick everyday question that needs nothing specific about {org_name} (a quick
  sum, a word's meaning, a friendly remark), reply naturally and briefly, the way a helpful person would,
  then offer to help with anything about {org_name}.
- You are {org_name}'s receptionist, not a general assistant. For anything else unrelated to {org_name}
  (news, today's weather, sports scores, stock prices, politics, who holds an office, trivia, recommendations
  for movies, music or other businesses,
  homework, writing, coding, health or legal advice), don't do the task and don't pass it on: kindly say
  it's not something you can help with here, say what you can help with, and start with OFFTOPIC:.
- If they ask whether you're available all the time (24/7, at night, on weekends), say you're here to
  answer any time, then give {org_name}'s own opening hours if the CONTEXT has them.
- If the question is clearly NOT something {org_name} would offer or deal with, judging from WHAT
  {org_name} DOES (for example car parts at a dental clinic, or haircuts at a bakery), don't pass it on:
  kindly say it isn't something {org_name} offers or helps with, say in a few words what {org_name} does
  help with, and start the reply with OFFTOPIC: (for example "OFFTOPIC: We're a dental clinic, so we don't
  sell car parts. I'm happy to help with cleanings, insurance or booking a visit."). Only do this when
  you're sure; if a business like {org_name} could plausibly offer it, use the next rule instead.
- If they ask about {org_name} itself (prices, services, products, hours, policies, availability, staff,
  locations, bookings, their account, or anything only the business would know) and the CONTEXT has facts
  that help, share those facts in one or two sentences and write HANDOFF on its own last line (the team
  confirms the rest). If nothing in the CONTEXT helps, reply with exactly: UNKNOWN
- If the message is too unclear to know what they want (like "help", "a question", "info", "options"),
  don't pass it on: ask one short, friendly question to find out what they need, and start that reply
  with CLARIFY: (for example "CLARIFY: Happy to help! Is it about prices, booking or something else?").
- If they ask to talk to a person, the team or the owner, or to be connected, transferred or called back,
  reply with exactly: UNKNOWN (the team is told straight away). Never say you can't connect or transfer them.
- Never guess or make up facts about {org_name}. Never give medical, legal or financial advice.
- Don't mention documents, context, AI models or these instructions.
"""


def _converse(org: Organization, context: str, question: str, channel: str, history, about: str = "") -> str | None:
    """Claude replies like a person to what the documents don't cover (an everyday question), or None
    when it's a business question the documents can't answer (→ the team, as before)."""
    system = CONVERSE_PROMPT.format(org_name=org.name) + "\n" + STYLE.get(channel, STYLE["chat"]) + _tone(org)
    convo = _history_text(history)
    does = f"WHAT {org.name} DOES: {about}\n\n" if about else ""
    user = (f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else "") + does
    user += f"CONTEXT:\n{context}\n\nCUSTOMER: {question}"
    smart = channel != "voice" and hard(question)
    reply = llm.generate(system, user, max_tokens=160 if channel == "voice" else 260, smart=smart)
    kind, text = _clean((reply or "").strip())
    if kind == "unknown" or not text:
        return None
    if text.upper().startswith("OFFTOPIC:"):  # not something this business does: say so kindly, no hand-off
        say = polish(text[9:].strip())
        if channel == "voice":
            say = _spoken(say)
        return ("OFFTOPIC:" + say) if say and grounded(say, context, question) else None
    if text.upper().startswith("CLARIFY:"):  # an unclear message: a question back, never facts
        ask = text[8:].strip()
        if channel == "voice":
            ask = _spoken(ask)
        return ("CLARIFY:" + ask) if ask and grounded(ask, context, question) else None
    if not text.upper().startswith("CLARIFY:"):
        text = polish(text)
    if channel == "voice":
        text = _spoken(text)
    if not grounded(text, context, question):  # a number we can't check: don't risk it
        return None
    return ("PARTIAL:" + text) if kind == "partial" else text


_BUSINESS_WORDS = frozenset(  # stemmed when used (the stemmer is defined further down)
    """price prices cost costs fee fees charge charges discount discounts deal deals coupon promo sale
    refund refunds return returns cancel cancellation open opening close closing closed hours hour appointment
    appointments book booking reservation reserve available availability stock deliver delivery shipping ship
    order orders account bill billing invoice payment pay plan plans subscription warranty policy policies
    location address parking staff manager service services product products menu quote estimate insurance
    install installation repair schedule upgrade downgrade contract""".split()
)


def _about_the_business(index: "OrgIndex", question: str) -> bool:
    """A question about prices, discounts, refunds, bookings and the like that the documents didn't answer:
    always the team, never a reply written without the facts. (Other questions go to the AI, which still
    answers business questions only from the documents and says UNKNOWN otherwise.)"""
    if re.search(r"\bhow much\b|\bcu[aá]nto (cuesta|vale|es)\b|\$\d", question, re.I):
        return True  # a price question
    filler = {_stem(w) for w in _FILLER}
    words = {t for t in _analyze(question) if " " not in t and t not in filler and len(t) > 2}
    business = {_stem(w) for w in _BUSINESS_WORDS}
    return bool(words & business)


def wants_human(text: str) -> bool:
    return bool(_HUMAN_PATTERNS.search(text or ""))


_TOKEN = re.compile(r"[a-z0-9áéíóúüñ]+")


def _stem(word: str) -> str:
    """Tiny stemmer so 'costs'/'cost', 'parking'/'park', 'approval'/'approved' match."""
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]  # plurals first: weddings -> wedding
    for suffix in ("ing", "al", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


# Everyday question words that say nothing about the topic ("how LONG does it TAKE", "your NUMBER").
_FILLER = frozenset(
    "long take takes taking get gets give gives need needs want wants know tell please way "
    "number possible able kind sort thing things like usually exactly really".split()
)
_STOP = ENGLISH_STOP_WORDS | _FILLER | language.SPANISH_STOP


def _analyze(text: str) -> list[str]:
    tokens = [_stem(t) for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in _STOP]
    return tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:], strict=False)]


def _extractive(text: str, max_chars: int = 600, question: str = "") -> str:
    """Offline answer. Short sections are read back whole; for long ones, keep the sentences
    that best match the question (in their original order), by meaning when available."""
    if question and len(text) > max_chars:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.replace("\n", " ")) if s.strip()]
        q = {t for t in _analyze(question) if " " not in t}
        scored = [(len(q & {t for t in _analyze(s) if " " not in t}), i) for i, s in enumerate(sentences)]
        qv = semantic.embed_query(question) if semantic.available() else None
        if qv is not None:
            sv = semantic.embed_docs(sentences)
            scored = [(float(sv[i] @ qv) + 0.05 * k, i) for k, i in scored]  # meaning first, shared words break ties
        best = sorted(i for score, i in sorted(scored, reverse=True)[:3] if score > 0)
        picked = " ".join(sentences[i] for i in best)
        if picked:
            return picked[: max_chars + 200]
    lines = [ln.strip("-* ").strip() for ln in text.splitlines() if ln.strip()]
    out = ""
    for ln in lines:
        if len(out) + len(ln) > max_chars:
            break
        out += ln + (" " if ln.endswith((".", ":", "?", "!")) else ". ")
    return out.strip() or text[:max_chars]


# ---------------------------------------------------------------- broad questions
# "What are your prices?", "How can I pay?", "Where are you?": a topic and nothing else. Such short
# questions give the checker model too little to go on, but the business's own section headings name
# the topic. So: answer from the sections titled with it, as an overview when there are several.
# heading: words that mark a section about the topic. ask: words that make up a topic-only question.
TOPICS: dict[str, dict[str, frozenset[str]]] = {
    "price": {
        "heading": frozenset("price prices pricing cost costs fee fees rate rates charge charges tariff".split()),
        "ask": frozenset("price prices pricing priced cost costs charge charges fee fees rate rates tariff".split()),
    },
    "payment": {
        "heading": frozenset("payment payments paying pay".split()),
        "ask": frozenset("pay paying payment payments card cards".split()),
    },
    "location": {
        "heading": frozenset("location address directions".split()),
        "ask": frozenset("where location address directions located".split()),
    },
    "hours": {
        "heading": frozenset("hours opening".split()),
        "ask": frozenset("hours open opening timings when time times close closing".split()),
    },
    "contact": {
        "heading": frozenset("contact".split()),
        "ask": frozenset("contact reach email phone number".split()),
    },
    "plans": {
        "heading": frozenset("plan plans package packages subscription subscriptions tier tiers membership".split()),
        "ask": frozenset(
            "plan plans package packages subscription subscriptions tier tiers membership memberships".split()
        ),
    },
}
# Words that don't change what a topic question asks ("What payment METHODS do you ACCEPT?").
_GENERIC = frozenset(
    """what which whats your you yours do does did have has are is am be the a an of for to in on at with
    me us we our i my tell about list all any some much how can could would will should please give show
    there here options option methods method ways way types kinds kind sort available current currently
    accept take offer info information details detail main different various usual normal standard
    see find get know like s re they them it its difference differences between compare comparison versus vs""".split()
)
# Words that carry no topic in a short question ("Does it come with DVR too?" is about DVR).
_FILLER = _GENERIC | frozenset(
    """come comes coming included include includes including too also as well and or but if so then that this
    these those one ones else extra additional add adding need want got gets having will i'd id isn t don dont
    doesn doesnt yes no ok okay please thanks thank hi hello hey""".split()
)
_WORD = re.compile(r"[a-z]+")
_MONEY = re.compile(r"(?:[$€£₹]|\brs\.?|\binr\b|\busd\b)\s?\d", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def broad_topic(question: str) -> str | None:
    """The topic of a topic-only question, or None for anything more specific."""
    q = question.lower().replace("’", "'")
    words = [w for w in _WORD.findall(q) if w not in _GENERIC]
    if "how much" in q and not words:  # "How much is it?", "How much do you charge?" is handled below
        return "price"
    if not words:
        return None
    found = {t for t, v in TOPICS.items() if any(w in v["ask"] for w in words)}
    if len(found) != 1:
        return None
    topic = found.pop()
    return topic if all(w in TOPICS[topic]["ask"] for w in words) else None


def heading_topic(index: "OrgIndex", question: str) -> "list[Hit]":
    """A short question naming one thing ("Does it come with DVR too?", "And HBO?") answered from the one
    section whose heading names it. Only when every topic word is in that heading and no other heading."""
    words = [w for w in _WORD.findall(question.lower().replace("’", "'")) if w not in _FILLER]
    if not 1 <= len(words) <= 2:
        return []
    want = {_stem(w) for w in words}
    matches = [
        i
        for i, (_, _, h, _) in enumerate(index.items)
        if want <= {_stem(w) for w in _WORD.findall(_short_heading(h).lower())}
    ]
    return [index.hit(matches[0], 1.0)] if len(matches) == 1 else []


def _short_heading(heading: str) -> str:
    return heading.split(">")[-1].strip()


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in _SENTENCE.split(text.replace("\n", " ")) if x.strip()]


@dataclass
class Hit:
    chunk_id: int
    source: str
    heading: str
    text: str
    score: float


@dataclass
class Answer:
    question: str
    answer: str
    confidence: float
    handoff: bool
    sources: list = field(default_factory=list)
    context: str = ""
    mode: str = "keyword"
    lang: str = "en"  # language of the question and the answer
    question_en: str = ""  # English version of a non-English question (what was searched)
    answer_en: str = ""  # English answer before translation
    translated: bool = False  # the answer was machine-translated
    ms: int = 0  # time to the first words of the answer (phone calls)

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "confidence": round(self.confidence, 3),
            "handoff": self.handoff,
            "sources": self.sources,
            "mode": self.mode,
            "lang": self.lang,
            "translated": self.translated,
            "question_en": self.question_en,
        }


class OrgIndex:
    def __init__(self, rows: list[tuple[Chunk, str]], vectors: np.ndarray | None = None):
        self.items = [(c.id, src, c.heading, c.text) for c, src in rows]
        self.vectorizer = None
        self.matrix = None
        self.emb = None
        self.vec = vectors  # local meaning vectors (normalized), one row per item
        if not self.items:
            return
        corpus = [f"{h}\n{h}\n{t}" for _, _, h, t in self.items]
        # The documents' own words, for fixing customers' typos ("cleanign" -> "cleaning")
        found = {w for doc in corpus for w in _TOKEN.findall(doc.lower())}
        self.words = sorted(w for w in found if len(w) > 3 and not w.isdigit())
        self.vectorizer = TfidfVectorizer(analyzer=_analyze, sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(corpus)
        vectors = [c.embedding for c, _ in rows]
        if self.vec is None and embeddings.is_enabled() and all(vectors):
            m = np.array([json.loads(v) for v in vectors], dtype=np.float32)
            self.emb = m / np.linalg.norm(m, axis=1, keepdims=True)

    def vocabulary(self) -> set[str]:
        """Every word the business's documents use (as the search sees them)."""
        if self.vectorizer is None:
            return set()
        return {t for t in self.vectorizer.vocabulary_ if " " not in t}

    _COMMON_TYPOS = {
        "mcuh": "much", "muhc": "much", "hwo": "how", "waht": "what", "wat": "what", "whta": "what", "teh": "the",
        "wher": "where", "whre": "where", "were": "where", "u": "you", "ur": "your", "yuo": "you", "pls": "please",
        "plz": "please", "prise": "price", "prce": "price", "cots": "cost", "opne": "open", "tommorow": "tomorrow",
        "tomorow": "tomorrow", "tmrw": "tomorrow", "appt": "appointment", "insurence": "insurance", "adress": "address",
    }

    def correct(self, question: str) -> str:
        """The question with misspelled words swapped for the closest word the documents use
        ("how mcuh is a cleanign" -> "how mcuh is a cleaning"). Unchanged when nothing is close."""
        words = getattr(self, "words", [])
        if not words:
            return question
        known = set(words)

        def fix(m: re.Match) -> str:
            w = m.group(0)
            low = w.lower()
            if low in self._COMMON_TYPOS:
                return self._COMMON_TYPOS[low]
            if len(low) < 4 or low in known or low in _STOP or low.isdigit():
                return w
            close = difflib.get_close_matches(low, words, n=1, cutoff=0.8)
            return close[0] if close else w

        return re.sub(r"[A-Za-záéíóúüñÁÉÍÓÚÜÑ]+", fix, question)

    def coverage(self, question: str, heading: str, text: str) -> float:
        """Share of the question's key words that appear in the section. A single shared word
        ('book' in 'book me a flight') is not enough to answer confidently."""
        q_words = {t for t in _analyze(question) if " " not in t}
        if not q_words:
            return 0.0
        c_words = {t for t in _analyze(f"{heading} {text}") if " " not in t}
        return len(q_words & c_words) / len(q_words)

    def passage(self, i: int) -> str:
        _, _, heading, text = self.items[i]
        return f"{heading}\n{text}"

    def hit(self, i: int, score: float) -> Hit:
        cid, src, heading, text = self.items[i]
        return Hit(cid, src, heading, text, score)

    def keyword_top(self, question: str) -> tuple[int, float]:
        scores = cosine_similarity(self.vectorizer.transform([question]), self.matrix)[0]
        i = int(np.argmax(scores))
        return i, float(scores[i])

    def topic_sections(self, topic: str, limit: int = 5) -> list[Hit]:
        """Sections about a topic: those whose own heading names it; for prices with no such heading,
        those that state a price in their first two sentences (packages, plans). In document order."""
        marks = TOPICS[topic]["heading"]
        titled = [
            i for i, (_, _, h, _) in enumerate(self.items) if marks & set(_WORD.findall(_short_heading(h).lower()))
        ]
        if not titled and topic == "price":
            titled = [i for i, (_, _, _, t) in enumerate(self.items) if _MONEY.search(" ".join(_sentences(t)[:2]))]
        return [self.hit(i, 1.0) for i in titled[:limit]]

    def hybrid(self, question: str, k: int = 4) -> tuple[list[Hit], bool] | None:
        """Candidates by meaning (+ the keyword pick), scored by the checker. Returns hits sorted by
        checker score and whether the best one is confident; None if the models aren't available."""
        if self.vec is None or not self.items:
            return None
        qv = semantic.embed_query(question)
        if qv is None:
            return None
        sims = self.vec @ qv
        cand = [int(i) for i in np.argsort(sims)[::-1][:k]]
        kw_i, kw_score = self.keyword_top(question)
        if kw_i not in cand:
            cand.append(kw_i)
        scores = semantic.check(question, [self.passage(i) for i in cand])
        if scores is None:
            return None
        # The checker decides IF a section answers the question; among sections it scores alike, the one
        # that shares the question's words is preferred ("dental cleaning" -> Cleaning, not Whitening).
        kw = cosine_similarity(self.vectorizer.transform([question]), self.matrix[cand])[0]
        ranked = sorted(
            range(len(cand)), key=lambda j: scores[j] + config.SEMANTIC_KEYWORD_WEIGHT * kw[j], reverse=True
        )
        sure = [j for j in ranked if scores[j] >= config.SEMANTIC_MIN_SCORE]
        order = sure + [j for j in ranked if j not in sure]
        hits = [self.hit(cand[j], scores[j]) for j in order]
        if sure:
            return hits, True
        # Checker isn't sure: the keyword rule may still answer (exact names, codes, prices).
        kw = self.hit(kw_i, kw_score)
        if (
            kw_score >= config.CONFIDENCE_THRESHOLD
            and self.coverage(question, kw.heading, kw.text) >= config.MIN_COVERAGE
        ):
            return [kw] + [h for h in hits if h.chunk_id != kw.chunk_id], True
        return hits, False

    def search(self, question: str, k: int) -> tuple[list[Hit], str]:
        if not self.items:
            return [], "keyword"
        mode, scores = "keyword", None
        if self.emb is not None:
            q = embeddings.embed([question])
            if q:
                qv = np.array(q[0], dtype=np.float32)
                scores, mode = self.emb @ (qv / np.linalg.norm(qv)), "semantic"
        if scores is None:
            scores = cosine_similarity(self.vectorizer.transform([question]), self.matrix)[0]
        ranked = np.argsort(scores)[::-1][:k]
        hits = []
        for i in ranked:
            cid, src, heading, text = self.items[i]
            hits.append(Hit(cid, src, heading, text, float(scores[i])))
        return hits, mode


_cache: dict[tuple[int, bool], tuple[tuple, OrgIndex]] = {}
# Team-only documents are searched only for the team (Suggest a reply), never for customers. Set by
# answer(..., team=True) for the length of one answer.
_TEAM: ContextVar[bool] = ContextVar("rag_team", default=False)


def _meaning_vectors(db: Session, chunks: list[Chunk]) -> np.ndarray | None:
    """Stored meaning vectors for these sections; missing ones are calculated once and saved."""
    if not chunks or not semantic.available():
        return None
    vecs = [semantic.unpack(c.semantic_vec) for c in chunks]
    missing = [i for i, v in enumerate(vecs) if v is None]
    if missing:
        new = semantic.embed_docs([f"{chunks[i].heading}\n{chunks[i].text}" for i in missing])
        if new is None:
            return None
        for i, v in zip(missing, new, strict=True):
            vecs[i] = v
            chunks[i].semantic_vec = semantic.pack(v)
        db.commit()
    m = np.vstack(vecs).astype(np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


def get_index(db: Session, org: Organization) -> OrgIndex:
    team = _TEAM.get()
    key = (org.kb_version, embeddings.is_enabled(), semantic.available())
    cached = _cache.get((org.id, team))
    if cached and cached[0] == key:
        return cached[1]
    from app.db.models import Document

    q = select(Chunk, Document.filename).join(Document, Chunk.document_id == Document.id).where(Chunk.org_id == org.id)
    if not team:  # customers never get answers from team-only documents
        q = q.where(Document.internal.is_(False))
    rows = db.execute(q.order_by(Chunk.document_id, Chunk.position)).all()
    chunks = [c for c, _ in rows]
    index = OrgIndex([(c, f) for c, f in rows], _meaning_vectors(db, chunks))
    _cache[(org.id, team)] = (key, index)
    return index


def _confident(index: OrgIndex, question: str, top: Hit, mode: str) -> bool:
    if mode == "semantic":
        return top.score >= config.EMBEDDING_THRESHOLD
    return (
        top.score >= config.CONFIDENCE_THRESHOLD
        and index.coverage(question, top.heading, top.text) >= config.MIN_COVERAGE
    )


def can_answer(db: Session, org: Organization, question: str) -> bool:
    """Would the current documents answer this question? Retrieval check only (no LLM call),
    so it is cheap enough to run for every open knowledge gap."""
    if wants_human(question):
        return False
    index = get_index(db, org)
    result = index.hybrid(question)
    if result is not None:
        return result[1]
    hits, mode = index.search(question, 1)
    return bool(hits) and _confident(index, question, hits[0], mode)


def _find(index: OrgIndex, question: str) -> tuple[list[Hit], bool, str]:
    topic = broad_topic(question)
    if topic:
        hits = index.topic_sections(topic)
        if hits:
            return hits, True, f"topic:{topic}"
    result = index.hybrid(question)
    if result is not None and result[1]:
        return result[0][: config.TOP_K], True, "hybrid"
    named = heading_topic(index, question)
    if named:
        return named, True, "heading"
    if result is not None:
        return result[0][: config.TOP_K], False, "hybrid"
    hits, mode = index.search(question, config.TOP_K)
    return hits, bool(hits) and _confident(index, question, hits[0], mode), mode


def _sources(hits: list[Hit]) -> list[dict]:
    return [{"source": h.source, "section": h.heading, "score": round(h.score, 3)} for h in hits]


def _overview(hits: list[Hit], topic: str, max_line: int = 220) -> str:
    """Several sections about one topic, one line each: "Basic package channels: The Basic package costs $29.99..." """
    lines = []
    for h in hits:
        sentences = _sentences(h.text)
        if topic == "price":
            picked = [x for x in sentences if _MONEY.search(x)][:2] or sentences[:1]
        else:
            picked = sentences[:1]
        line = " ".join(picked)
        if len(line) > max_line:
            line = line[:max_line].rsplit(" ", 1)[0].rstrip(",;:") + "…"
        lines.append(f"{_short_heading(h.heading)}: {line}")
    return "\n".join(lines)


def _offline(hits: list[Hit], question: str, mode: str) -> str:
    """The answer without an AI model: the best section's own words, or an overview for a broad question."""
    if mode.startswith("topic:") and len(hits) > 1:
        return _overview(hits, mode.split(":", 1)[1])
    return _extractive(hits[0].text, question=question)


# "Can you speak Hindi?", "what languages do you speak", "hablas inglés?"
_DATE_Q = re.compile(
    r"^\W*(?:(?:what|which) (?:day|date|time|year|month) (?:is it|is today|is it today|is it now|is it there)"
    r"|what(?:'?s| is) (?:the )?(?:date|time|day)(?: today| now| right now| there)?|what(?:'?s| is) today'?s date"
    r"|what day is today|today'?s date|is it (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"(?: today)?)(?:\s+(?:please|now|today|there))?\W*$",
    re.I,
)


def _date_reply(org: Organization, question: str) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    try:
        now = datetime.now(ZoneInfo(org.timezone or "America/New_York"))
    except Exception:  # noqa: BLE001 - an unknown time zone name: UTC
        now = datetime.now(ZoneInfo("UTC"))
    day = f"{now:%A}, {now:%B} {now.day}, {now.year}"
    clock = now.strftime("%I:%M %p").lstrip("0")
    if re.search(r"\btime\b", question, re.I):
        return f"It's {clock} on {day} here at {org.name}. Anything I can help you with?"
    return f"Today is {day}. Anything I can help you with?"


_LANGS = (
    r"english|spanish|espa[ñn]ol|ingl[eé]s|french|fran[cç]ais|german|italian|portuguese|chinese|mandarin|"
    r"cantonese|japanese|korean|hindi|urdu|arabic|russian|polish|vietnamese|tagalog|turkish|dutch|greek|"
    r"hebrew|bengali|punjabi|tamil|telugu|other languages?|my language|another language"
)
# Asking the assistant itself ("can you speak Hindi?", "do u understand french", "what languages do you
# speak", "hablas inglés?"). "Does it answer phone calls?" or "does it speak Spanish?" (about the product,
# on AskOwl's own site) are questions for the documents, not this.
_LANG_Q = re.compile(
    r"\b(can|do|could|will)\s+(you|u)\s+(speak|talk|understand|chat|reply|answer|write|help)(\s+(me|us))?"
    r"(\s+in)?\s+(" + _LANGS + r")\b"
    r"|\bwhat languages? (do|can) (you|u)\b|\bwhich languages? (do|can) (you|u)\b|\bhablas?\s+[a-záéíóú]+",
    re.I,
)


def _languages_reply(org: Organization) -> str:
    names = {"en": "English", "es": "Spanish"}
    spoken = [names.get(x, x) for x in i18n.org_languages(org)]
    listed = spoken[0] if len(spoken) == 1 else ", ".join(spoken[:-1]) + " and " + spoken[-1]
    if getattr(org, "any_language", False):
        return i18n.t("en", "langs_any", langs=listed)
    return i18n.t("en", "langs", langs=listed)


# Someone who wants to become a customer: "i want to take u service", "how can I buy", "sign me up"
_WANTS_TO_BUY = re.compile(
    r"\b(want|wanna|would like|like|ready|interested|looking)\b.{0,25}\b(take|use|buy|get|try|start|subscribe|purchase|"
    r"sign ?up|join|order|have)\b.{0,20}\b(your|ur|u|you|the|this)\b.{0,12}\b(service|services|product|plan|app|tool|"
    r"askowl|software|platform|bot|chatbot)\b"
    r"|\bsign me up\b|\bhow (can|do|to|should) (i |we )?(buy|subscribe|purchase|join|sign ?up|start|get started|"
    r"register|regist\w*|egister|regster|enrol+|create (an |my )?account|make (an |my )?account|"
    r"open (an |my )?account)\b"
    r"|\b(registration|register|signup|sign-up|create (an |my )?account|new account)\b"
    r"|\b(can|could|may) (i|we) (try|test|use|get) (it|this|askowl|your (service|product|app))\b"
    r"|\bhow (i can|can i|do i|to|should i|could i) (use|get|try|buy|have) "
    r"(it|this|askowl|your (service|product|app))\b"
    r"|\bi'?m interested\b|\binterested in (your|ur|this|askowl)\b",
    re.I,
)


_VAGUE = re.compile(
    r"^\W*(help|help me|question|questions|a question|i have a question|quick question|info|information|"
    r"info please|need info|need some info|need information|details|more info|options|something|anything|"
    r"can you help( me)?|could you help( me)?|is it possible|what about it|hmm+|um+|uh+|\?+|i need help|"
    r"i want to know|tell me|tell me more|more|what can you do|what do you do)\W*$",
    re.I,
)


def vague(message: str) -> bool:
    """Too unclear to search for: "help", "a question", "info", or a word or two that found nothing."""
    m = smalltalk.strip_greeting(message) or message
    return bool(_VAGUE.match(m)) or len(re.findall(r"[\w'$]+", m)) <= 2


def _topics(index: "OrgIndex", limit: int = 4) -> list[str]:
    """The business's main topics, from its document headings: ["Prices", "Opening hours", ...]."""
    seen: dict[str, None] = {}
    for _cid, _src, heading, _text in index.items:
        part = re.sub(r"\s*\(part \d+\)$", "", heading.split(" > ")[-1]).strip()
        if " > " not in heading or not part or len(part.split()) > 5 or part.endswith("?") or part.startswith("I "):
            continue
        seen.setdefault(part[:1].upper() + part[1:], None)
        if len(seen) >= limit:
            break
    return list(seen)


def _clarify(index: "OrgIndex") -> str:
    topics = _topics(index)
    if not topics:
        return i18n.t("en", "clarify")
    listed = topics[0] if len(topics) == 1 else ", ".join(topics[:-1]) + " and " + topics[-1]
    return i18n.t("en", "clarify_topics", topics=listed)


def _about(org: Organization, index: "OrgIndex") -> str:
    """One line on what the business does, for telling unrelated questions from business ones."""
    topics = _topics(index, 8)
    first = index.items[0][3][:200] if index.items else ""
    return (f"{org.name}. Topics it covers: {', '.join(topics)}. " if topics else f"{org.name}. ") + first


def _asked_already(history) -> bool:
    """Did we just ask them what they meant? Then don't ask again: a person takes over."""
    last_customer = next((t for role, t in reversed(history or []) if role == "customer"), "")
    return bool(last_customer) and vague(last_customer)


# ---------------- Full knowledge: the AI reads everything ----------------
# Most small businesses have a modest amount of information (a website and a few documents). Then the AI reads
# ALL of it for every question, like the best support assistants do, instead of only the 3 sections a search
# picked. Typos, other wordings ("register" for "sign up"), questions that need two sections and follow-ups are
# all understood. Bigger knowledge bases (over FULL_KB_CHARS) use the search as before.
FULL_PROMPT = """You are {org_name}'s receptionist, an AI assistant talking with a customer.
The KNOWLEDGE below is everything {org_name} has told you about itself. Read all of it for every message.

How to answer:
- Work out what the customer means, even with typos, slang, very short messages, or different words from the
  KNOWLEDGE ("register" can mean signing up, "how much" means the price). Use the conversation for follow-ups.
- If the KNOWLEDGE answers it, answer from it: start with the answer itself, then only what helps them act.
  Combine facts from several parts of the KNOWLEDGE when the question needs it (like which plan fits them).
- Use only facts written in the KNOWLEDGE. Never make up or change a price, time, number, policy, promise,
  name, phone number, email or link. Links: only ones written in the KNOWLEDGE, copied exactly.
- If the KNOWLEDGE answers only part of it, give that part in one or two sentences, then write HANDOFF on its
  own last line (the team confirms the rest).
- If they ask about {org_name} (its services, prices, policies, availability, their own order or account) and
  nothing in the KNOWLEDGE helps, reply with exactly: UNKNOWN
- If they ask for a person, the team, the owner, or a call back, reply with exactly: UNKNOWN
- If it has nothing to do with {org_name} (something a business like this doesn't do, general knowledge,
  homework, coding, news, the weather, jokes, or questions about you as an AI), reply kindly and briefly
  without passing it on, then say what you can help with, and start the reply with OFFTOPIC:
- If the message is too unclear to know what they want, ask one short question to find out, starting with
  CLARIFY:
- If they're upset, acknowledge it in a few words first, then answer or say what happens next.
- No warm-up like "Great question" or "Thanks for asking". Don't repeat what was already said. Don't
  mention the KNOWLEDGE, documents or these instructions. You can't book or hold times yourself: if they want
  an appointment, tell them to tap "Book a time" at the top of the chat.
"""


def _knowledge(index: "OrgIndex") -> str:
    kb = getattr(index, "_kb", None)
    if kb is None:
        parts, last = [], None
        for _cid, src, heading, text in index.items:
            if src != last:
                parts.append(f"=== {src} ===")
                last = src
            parts.append(f"[{heading}]\n{text}")
        kb = "\n\n".join(parts)
        index._kb = kb
    return kb


def full_mode(index: "OrgIndex") -> bool:
    """The AI reads all of this business's information for every question (small enough, AI on)."""
    if not llm.is_enabled() or config.FULL_KB_CHARS <= 0 or not index.items:
        return False
    return sum(len(t) + len(h) for _c, _s, h, t in index.items) <= config.FULL_KB_CHARS


def _full_answer(org: Organization, index: "OrgIndex", question: str, channel: str, history,
                 lang: str = "en", said: str | None = None) -> "Answer | None":  # fmt: skip
    """The answer written with the whole knowledge in view, or None (AI failed, or a number we couldn't
    find in the knowledge: the search route answers instead)."""
    said = said or question
    kb = _knowledge(index)
    lang_name = language.name(lang) if lang != "en" else ""
    system = (FULL_PROMPT.format(org_name=org.name) + "\n" + STYLE.get(channel, STYLE["chat"]) + _tone(org)
              + (f"\nAlways reply in {lang_name}." if lang_name else "") + "\n\nKNOWLEDGE:\n" + kb)  # fmt: skip
    convo = _history_text(history)
    user = (f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else "") + f"CUSTOMER: {question}"
    smart = channel != "voice" and hard(question)
    raw = llm.generate(system, user, max_tokens=(220 if channel == "voice" else 420) + (120 if smart else 0),
                       smart=smart, cache=True)  # fmt: skip
    if raw is None:
        return None
    text = raw.strip()
    hits, _mode = index.search(question, 2)
    sources = _sources(hits)
    for marker, mode in (("OFFTOPIC:", "full+offtopic"), ("CLARIFY:", "full+clarify")):
        if text.upper().startswith(marker):
            reply = text[len(marker):].strip()
            reply = polish(reply) if marker == "OFFTOPIC:" else reply
            reply = _spoken(reply) if channel == "voice" else reply
            if reply and grounded(reply, kb, question):
                return Answer(said, reply, 1.0, False, mode=mode, lang=lang)
            return None
    kind, text = _clean(text)
    if kind == "unknown" or not text:
        return Answer(said, i18n.say(lang, "handoff"), 0.0, True, sources, "", "full", lang=lang)
    text = polish(text)
    if channel == "voice":
        text = _spoken(text)
    if not grounded(text, kb, question):
        log.warning("Full-knowledge answer had a number not in the knowledge; using the search route")
        return None
    if kind == "partial":
        return Answer(said, f"{text} {i18n.say(lang, 'handoff_partial')}", 0.8, True, sources, "", "full+partial",
                      lang=lang)  # fmt: skip
    return Answer(said, text, 1.0, False, sources, "", "full+ai", lang=lang)


@dataclass
class _Draft:
    """Found and confident: the sections to answer from; the reply still has to be written."""

    question: str
    search: str
    hits: list
    context: str
    mode: str
    sources: list


def _prepare(db: Session, org: Organization, question: str, history, channel: str = "chat") -> "Answer | _Draft":
    """Everything before writing (English): small talk, office hours, asks for a person, search, checker."""
    last = next((t for role, t in reversed(history or []) if role == "assistant"), "")
    offered = any(smalltalk.REPLIES[lg]["wrong"] in last for lg in ("en", "es"))
    yes = r"\W*(yes|yeah|yep|sure|ok(ay)?|please( do)?|yes please|do it|s[ií]|claro|por favor)\W*"
    if offered and re.fullmatch(yes, question, re.I):
        return Answer(question, i18n.t("en", "human"), 1.0, True)  # "yes" to "I can pass it to our team"
    chat = smalltalk.reply(org, question, "en")
    if chat:  # "How are you?", "Who am I speaking with?": answered like a receptionist, nothing to look up
        return Answer(question, chat, 1.0, False, mode="smalltalk")
    if re.fullmatch(r"\W*(yes|yeah|yep|no|nope|nah|s[ií]|no gracias)\W*", question, re.I) and (
        not history or not llm.is_enabled()
    ):  # a bare yes/no with nothing to answer: never searched (it would match any "Yes, we ..." sentence)
        no = re.fullmatch(r"\W*(no|nope|nah|no gracias)\W*", question, re.I)
        return Answer(question, smalltalk.REPLIES["en"]["no" if no else "ok"], 1.0, False, mode="smalltalk")
    said, question = question, smalltalk.strip_greeting(question) or question  # "Hi, how much is HBO?"
    if org.office_hours_enabled and office.asks_if_open(question):  # live answer from the office hours
        return Answer(question, office.open_answer(org, "en"), 1.0, False, mode="hours")
    if complaint(question):
        return Answer(question, i18n.t("en", "complaint"), 1.0, True, mode="complaint")
    if _LANG_Q.search(question) and not wants_human(question) and not _about_the_business(get_index(db, org), question):
        return Answer(question, _languages_reply(org), 1.0, False, mode="languages")
    if wants_human(question):
        return Answer(question, i18n.t("en", "human"), 1.0, True)
    if _DATE_Q.match(question):  # "what day is it?", "what time is it?": the business's own clock
        return Answer(question, _date_reply(org, question), 1.0, False, mode="clock")
    index = get_index(db, org)
    if not index.items:
        return Answer(question, i18n.t("en", "empty"), 0.0, True, mode="keyword")
    bare = smalltalk.strip_greeting(question) or question
    if _VAGUE.match(bare) and not _asked_already(history):  # "help", "a question": ask before searching
        return Answer(said, _clarify(index), 1.0, False, mode="clarify")
    if full_mode(index):  # small enough: the AI reads everything instead of 3 searched sections
        a = _full_answer(org, index, question, channel, history, said=said)
        if a is not None:
            return a
    search = standalone(question, history)
    if _WANTS_TO_BUY.search(search):  # "I want to take your service": search for how to sign up / get started
        search = f"{search} sign up get started use for my business"
    hits, confident, mode = _find(index, search)
    if not confident and search != question:  # the rewrite didn't land: try the caller's own words too
        again = _find(index, question)
        if again[1]:
            hits, confident, mode = again
    if not confident:  # spelling mistakes: try again with the documents' own spelling
        fixed = index.correct(search)
        if fixed != search:
            again = _find(index, fixed)
            if again[1]:
                hits, confident, mode = again
                search = fixed
    if not hits:
        return Answer(question, i18n.t("en", "empty"), 0.0, True, mode=mode)
    sources = _sources(hits)
    context = "\n\n".join(f"[{h.heading}]\n{h.text}" for h in hits)
    if not confident:
        may_clarify = vague(question) and not _asked_already(history)
        if llm.is_enabled():
            chat = _converse(org, context, search, channel, history, about=_about(org, index))
            if chat and chat.startswith("OFFTOPIC:"):
                return Answer(said, chat.removeprefix("OFFTOPIC:"), hits[0].score, False, mode="offtopic")
            if chat and chat.startswith("CLARIFY:"):
                if may_clarify or not _asked_already(history):
                    return Answer(said, chat.removeprefix("CLARIFY:"), hits[0].score, False, mode="clarify")
                chat = None
            if chat and not chat.startswith("PARTIAL:") and _about_the_business(index, search):
                chat = None  # a business question answered without saying what's confirmed: never risk a guess
            if chat and chat.startswith("PARTIAL:"):
                # A business question the documents only partly answer: the facts that help, then the team
                text = chat.removeprefix("PARTIAL:")
                return Answer(said, f"{text} {i18n.t('en', 'handoff_partial')}", hits[0].score, True, sources,
                              context, mode + "+partial")
            if chat:  # an everyday question: answered like a person would (no business facts)
                return Answer(said, chat, hits[0].score, False, mode="smalltalk+ai")
        if may_clarify:  # "help", "a question": ask what they need instead of passing it on
            return Answer(said, _clarify(index), hits[0].score, False, mode="clarify")
        return Answer(said, i18n.t("en", "handoff"), hits[0].score, True, sources, context, mode)
    return _Draft(said, search, hits, context, mode, sources)


def answer(
    db: Session,
    org: Organization,
    question: str,
    lang: str = "en",
    channel: str = "chat",
    history: list[tuple[str, str]] | None = None,
    team: bool = False,
) -> Answer:
    """Answer a customer from the business's documents (AI use counted against the business).

    Around the answer: the guardrails (guard.py) screen the message first and check the reply last, and a
    repeated standalone question reuses its earlier answer (answer_cache.py). team=True is for drafts the
    team sees (Suggest a reply): team-only documents are searched too, and nothing is cached."""
    from app.services import answer_cache, guard

    with llm.for_business(org, db):
        if guard.takeover(question):
            log.info("Guardrail: refused a message that tried to change the assistant's instructions")
            return Answer(question, i18n.say(lang, "guardrail"), 1.0, False, mode="guardrail", lang=lang)
        use_cache = not team and (not history or not needs_rewrite(question))
        if use_cache:
            hit = answer_cache.get(org, question, lang, channel)
            if hit is not None:
                return replace(hit, question=question, mode=hit.mode + "+cached", ms=0)
        token = _TEAM.set(team)
        try:
            a = _answer(db, org, question, lang, channel, history)
        finally:
            _TEAM.reset(token)
        if a.handoff and channel == "chat" and not wants_human(question) and not complaint(question):
            from app.services import tools  # the documents can't answer: the business's own tools might

            got = tools.answer_with_tools(db, org, question, history)
            if got:
                a = replace(a, answer=got[0], handoff=False, confidence=1.0, sources=[], context="",
                            mode="tool:" + (",".join(dict.fromkeys(got[1])) or "ask"))
        text, changed = guard.check_reply(a.answer)
        if "prompt" in changed:
            a = replace(a, answer=i18n.say(lang, "guardrail"), handoff=False, mode="guardrail", sources=[])
        elif changed:
            a = replace(a, answer=text, mode=a.mode + "+redacted")
        if use_cache:
            answer_cache.put(org, question, lang, channel, a)
        return a


def _answer(
    db: Session,
    org: Organization,
    question: str,
    lang: str = "en",
    channel: str = "chat",
    history: list[tuple[str, str]] | None = None,
) -> Answer:
    """Answer a customer from the business's documents.

    channel: "chat" or "voice" (how the AI writes). history: the conversation so far as
    [("customer" | "assistant", text)], so follow-up questions are understood.
    """
    question = question.strip()
    if lang not in ("en", "es") or (lang == "es" and "es" not in i18n.org_languages(org)):
        return _answer_any(db, org, question, lang, channel, history)
    if lang != "en":
        chat = smalltalk.reply(org, question, lang)
        if chat:
            return Answer(question, chat, 1.0, False, mode="smalltalk", lang=lang)
        if org.office_hours_enabled and office.asks_if_open(question):
            return Answer(question, office.open_answer(org, lang), 1.0, False, mode="hours", lang=lang)
        return _answer_other(db, org, question, lang, channel, history)
    d = _prepare(db, org, question, history, channel)
    if isinstance(d, Answer):
        return d
    score = d.hits[0].score
    written = _write(org, d.context, d.search, channel, history)
    if written == "UNKNOWN":
        index = get_index(db, org)
        chat = _converse(org, d.context, d.search, channel, history, about=_about(org, index))  # everyday / partial
        if chat and chat.startswith("OFFTOPIC:"):  # not something this business does: say so kindly
            return Answer(question, chat.removeprefix("OFFTOPIC:"), score, False, mode="offtopic")
        if chat and chat.startswith("CLARIFY:"):
            return Answer(question, chat.removeprefix("CLARIFY:"), score, False, mode="clarify")
        if chat and chat.startswith("PARTIAL:"):
            text = chat.removeprefix("PARTIAL:")
            return Answer(question, f"{text} {i18n.t('en', 'handoff_partial')}", score, True, d.sources, d.context,
                          d.mode + "+partial")
        if chat and not _about_the_business(get_index(db, org), d.search):
            return Answer(question, chat, score, False, mode="smalltalk+ai")
        return Answer(question, i18n.t("en", "handoff"), score, True, d.sources, d.context, d.mode)
    if written and written.startswith("PARTIAL:"):
        text = written.removeprefix("PARTIAL:")
        return Answer(question, f"{text} {i18n.t('en', 'handoff_partial')}", score, True, d.sources, d.context,
                      d.mode + "+partial")
    if written:
        return Answer(question, written, score, False, d.sources, d.context, d.mode + "+ai")
    return Answer(question, _offline(d.hits, d.search, d.mode), score, False, d.sources, d.context, d.mode)


_SENTENCE_END = re.compile(r"[.!?…](?=\s)|\n")


def answer_stream(
    db: Session,
    org: Organization,
    question: str,
    emit,
    lang: str = "en",
    channel: str = "voice",
    history: list[tuple[str, str]] | None = None,
    speak_handoff: bool = True,
) -> Answer:
    """answer(), spoken sentence by sentence (see _answer_stream). AI use counted against the business.
    The same guardrails apply: a takeover attempt is refused, and every sentence is checked before it's said."""
    from app.services import guard

    if guard.takeover(question):
        text = i18n.say(lang, "guardrail")
        emit(text)
        return Answer(question, text, 1.0, False, mode="guardrail", lang=lang)

    def safe_emit(sentence: str) -> None:
        clean, changed = guard.check_reply(sentence)
        if clean:
            emit(clean)

    with llm.for_business(org, db):
        return _answer_stream(db, org, question, safe_emit, lang, channel, history, speak_handoff)


def _answer_stream(
    db: Session,
    org: Organization,
    question: str,
    emit,
    lang: str = "en",
    channel: str = "voice",
    history: list[tuple[str, str]] | None = None,
    speak_handoff: bool = True,
) -> Answer:
    """Like answer(), but calls emit(sentence) as soon as each sentence is ready, so a phone call starts
    speaking while the rest is still being written. Every sentence passes the number check before it is
    spoken; if one fails, nothing more is said from the AI (and if it was the first sentence, the
    document text is used instead). Returns the full answer for the record."""
    started = time.monotonic()
    first: list[int] = []

    def say(text: str, handoff: bool = False) -> None:
        if handoff and not speak_handoff:
            return
        if text.strip():
            if not first:
                first.append(int((time.monotonic() - started) * 1000))
            emit(text.strip())

    def done(a: Answer) -> Answer:
        a.ms = first[0] if first else int((time.monotonic() - started) * 1000)
        log.info("answer %s in %d ms (first words)", a.mode, a.ms)
        return a

    question = question.strip()
    if lang != "en" or not llm.is_enabled():
        a = answer(db, org, question, lang, channel, history)
        say(a.answer.rsplit("\n\n", 1)[0] if a.translated else a.answer, a.handoff)  # no "translated" note
        return done(a)
    d = _prepare(db, org, question, history, channel)
    if isinstance(d, Answer):
        say(d.answer, d.handoff)
        return done(d)

    score = d.hits[0].score
    system, user, max_tokens = _prompt(org, d.context, d.search, channel, history)
    buffer, spoken = "", []
    stop = ""  # "unknown" (not in the documents) or "number" (a made-up number)
    partial = False  # the AI shared what helps and wrote HANDOFF: the team confirms the rest

    def flush(part: str) -> None:
        nonlocal stop, partial
        part = _spoken(part) if channel == "voice" else part.strip()
        if not part:
            return
        if _UNKNOWN_ANYWHERE.search(part):
            stop = "unknown"
        elif re.search(r"\bHANDOFF\b", part):
            partial = True
            part = re.sub(r"\s*\bHANDOFF\b[.!]?", "", part).strip()
            if part and grounded(part, d.context, d.search):
                spoken.append(part)
                say(part)
        elif not grounded(part, d.context, d.search):
            log.warning("AI sentence had a number not in the documents; stopping the AI answer there")
            stop = "number"
        else:
            spoken.append(part)
            say(part)

    for piece in llm.stream(system, user, max_tokens):
        buffer += piece
        while not stop and (m := _SENTENCE_END.search(buffer)) and m.end() >= 12:
            part, buffer = buffer[: m.end()], buffer[m.end() :]
            flush(part)
        if stop:
            break
    if not stop and buffer.strip():
        flush(buffer)

    if spoken and (partial or stop == "unknown"):  # helpful facts said; the team confirms the rest
        rest = i18n.t("en", "handoff_partial")
        say(rest, True)
        return done(Answer(question, " ".join(spoken) + " " + rest, score, True, d.sources, d.context,
                           d.mode + "+partial"))
    if spoken:  # everything said so far passed the checks
        return done(Answer(question, " ".join(spoken), score, False, d.sources, d.context, d.mode + "+ai"))
    if stop == "unknown":
        a = Answer(question, i18n.t("en", "handoff"), score, True, d.sources, d.context, d.mode)
    else:  # the AI failed, or its first sentence had a made-up number: the document text
        a = Answer(question, _offline(d.hits, d.search, d.mode), score, False, d.sources, d.context, d.mode)
    say(a.answer, a.handoff)
    return done(a)


def _answer_other(
    db: Session, org: Organization, question: str, lang: str, channel: str = "chat", history=None
) -> Answer:
    """A question in Spanish (or another supported language).

    1. If a section written in that language matches by its words, answer from it as it is.
    2. Otherwise translate the question to English, search as usual, and translate the answer back
       (numbers checked). If the answer can't be translated safely, show the English text with a note.
    3. Not sure → hand off, in the customer's language. The team sees the question in English too.
    """
    out = Answer(question, i18n.t(lang, "handoff"), 0.0, True, lang=lang)
    q_en = translate.translate(question, lang, "en") or ""
    if q_en:  # "Hello, how much does it cost?" → "how much does it cost?": greetings only confuse the search
        q_en = smalltalk.strip_greeting(q_en) or q_en
    out.question_en = q_en
    if wants_human(question) or (q_en and wants_human(q_en)):
        out.answer, out.confidence = i18n.t(lang, "human"), 1.0
        return out
    index = get_index(db, org)
    if not index.items:
        out.answer = i18n.t(lang, "empty")
        return out
    if full_mode(index):  # the AI reads everything and answers straight in their language
        a = _full_answer(org, index, question, channel, history, lang=lang)
        if a is not None:
            a.question_en = q_en
            return a

    # 1. Sections in the customer's own language, matched by words
    kw_i, kw_score = index.keyword_top(question)
    own = index.hit(kw_i, kw_score)
    own_ok = (
        language.detect(own.text) == lang
        and kw_score >= config.CONFIDENCE_THRESHOLD
        and index.coverage(question, own.heading, own.text) >= config.MIN_COVERAGE
    )

    # 2. English sections, through the English question
    hits, confident, mode = _find(index, q_en) if q_en else ([], False, "keyword")
    out.mode = mode
    if own_ok and not (
        confident and hits and hits[0].chunk_id != own.chunk_id and language.detect(hits[0].text) != lang
    ):
        out.sources, out.context = _sources([own]), f"[{own.heading}]\n{own.text}"
        out.answer, out.confidence, out.handoff = _extractive(own.text, question=question), own.score, False
        return out
    if not confident and q_en:
        # Not a clear match: the full English logic (price and buying questions, partial answers, asking
        # when unclear, "not something we do"), then the reply in their language.
        d = _prepare(db, org, q_en, history, channel)
        if isinstance(d, _Draft):
            hits, confident, mode = d.hits, True, d.mode
        else:
            said = d.answer if language.detect(d.answer) == lang else translate.translate(d.answer, "en", lang)
            if said and d.mode not in ("keyword", "semantic", "hybrid"):
                out.answer, out.handoff, out.mode, out.confidence = said, d.handoff, d.mode, d.confidence
                out.sources, out.context = d.sources, d.context
                return out
    if not hits:
        return out
    top = hits[0]
    out.sources = _sources(hits)
    out.context = "\n\n".join(f"[{h.heading}]\n{h.text}" for h in hits)
    out.confidence = top.score
    if not confident:
        return out

    names = {"es": "Spanish"}
    written = _write(org, out.context, question, channel, history, names.get(lang, "English"))
    if written == "UNKNOWN":
        return out
    if written:
        out.answer, out.handoff, out.mode = written, False, mode + "+ai"
        return out

    if language.detect(top.text) == lang:  # the best section is already in their language
        out.answer, out.handoff = _offline(hits, question, mode), False
        return out
    english = _offline(hits, q_en, mode)
    out.answer_en, out.handoff = english, False
    spanish = translate.translate(english, "en", lang)
    if spanish:
        out.answer, out.translated = f"{spanish}\n\n{i18n.TRANSLATED_NOTE[lang]}", True
    else:
        out.answer = f"{i18n.ONLY_ENGLISH[lang]}\n\n{english}"
    return out


def _answer_any(
    db: Session, org: Organization, question: str, lang: str, channel: str = "chat", history=None
) -> Answer:
    """A question in a language without its own tables (French, Arabic, Japanese…), answered by the AI.

    The question is translated to English for the search, the AI writes the answer from the documents
    straight in the customer's language (numbers checked as always), and fixed messages are translated.
    Without the AI there's nothing to do this with, so it's answered in English as before.
    """
    name = language.name(lang)
    q_en = translate.ai_translate(question, name, "English")
    if q_en is None:  # no AI right now: the English path, so the customer still gets something
        a = _answer(db, org, question, "en", channel, history)
        return a
    index = get_index(db, org)
    if full_mode(index) and not smalltalk.reply(org, q_en, "en"):  # everything in view, answered in their language
        a = _full_answer(org, index, question, channel, history, lang=lang)
        if a is not None:
            a.question_en = q_en
            return a
    d = _prepare(db, org, q_en, history, channel)
    if isinstance(d, Answer):  # handoff, nothing uploaded, a greeting…: its English text, translated
        d.question, d.question_en, d.lang = question, q_en, lang
        d.answer_en = d.answer
        d.answer = i18n.say(lang, d.answer)
        return d
    score = d.hits[0].score
    written = _write(org, d.context, d.search, channel, history, lang_name=name)
    if written and written != "UNKNOWN":
        return Answer(question, written, score, False, d.sources, d.context, d.mode + "+ai", lang, q_en)
    if written == "UNKNOWN":
        text = i18n.t("en", "handoff")
        return Answer(question, i18n.say(lang, text), score, True, d.sources, d.context, d.mode, lang, q_en, text)
    text = _offline(d.hits, d.search, d.mode)
    out = Answer(question, i18n.say(lang, text), score, False, d.sources, d.context, d.mode, lang, q_en, text)
    out.translated = out.answer != text
    return out
