"""RAG brain, per business.

Each organization has its own index built from its own chunks in the database, so one
business can never retrieve another's documents. The index is cached and rebuilt when
the org's documents change (Organization.kb_version).

Search: semantic embeddings when available (OPENAI_API_KEY), otherwise TF-IDF keywords.
Answer: LLM grounded in the retrieved sections when a key is set, otherwise the best section.
Handoff: caller asks for a person / sounds upset, low similarity, or weak keyword coverage.
"""

import json
import re
from dataclasses import dataclass, field

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Chunk, Organization
from app.services import embeddings, llm

HANDOFF_MESSAGE = (
    "I'm not completely sure about that one, so I'll connect you with a member of our team who can help."
)
HUMAN_REQUEST_MESSAGE = "Of course. I'm connecting you with a member of our team now."
EMPTY_KB_MESSAGE = "I don't have any information loaded yet, so I'll connect you with a member of our team."

_HUMAN_PATTERNS = re.compile(
    r"\b(human|real person|live person|agent|representative|operator|speak to (someone|somebody|a person)"
    r"|talk to (someone|somebody|a person)|manager|supervisor)\b"
    r"|\b(angry|furious|ridiculous|unacceptable|lawyer|sue)\b",
    re.I,
)

SYSTEM_PROMPT = """You are the virtual assistant for {org_name}.
Answer ONLY with facts from the CONTEXT. Be warm, short and clear, as if speaking on the phone
(max 4 sentences, or a short numbered list of steps). Never invent prices, policies or times.
If the CONTEXT does not contain the answer, reply with exactly: UNKNOWN"""


def wants_human(text: str) -> bool:
    return bool(_HUMAN_PATTERNS.search(text or ""))


_TOKEN = re.compile(r"[a-z0-9]+")


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "s"):
        if len(word) > 4 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _analyze(text: str) -> list[str]:
    tokens = [_stem(t) for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in ENGLISH_STOP_WORDS]
    return tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:], strict=False)]


def _coverage(question: str, heading: str, text: str) -> float:
    q_words = {t for t in _analyze(question) if " " not in t}
    if not q_words:
        return 0.0
    c_words = {t for t in _analyze(f"{heading} {text}") if " " not in t}
    return len(q_words & c_words) / len(q_words)


def _extractive(text: str, max_chars: int = 600) -> str:
    lines = [ln.strip("-* ").strip() for ln in text.splitlines() if ln.strip()]
    out = ""
    for ln in lines:
        if len(out) + len(ln) > max_chars:
            break
        out += ln + (" " if ln.endswith((".", ":", "?", "!")) else ". ")
    return out.strip() or text[:max_chars]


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

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "confidence": round(self.confidence, 3),
            "handoff": self.handoff,
            "sources": self.sources,
            "mode": self.mode,
        }


class OrgIndex:
    def __init__(self, rows: list[tuple[Chunk, str]]):
        self.items = [(c.id, src, c.heading, c.text) for c, src in rows]
        self.vectorizer = None
        self.matrix = None
        self.emb = None
        if not self.items:
            return
        corpus = [f"{h}\n{h}\n{t}" for _, _, h, t in self.items]
        self.vectorizer = TfidfVectorizer(analyzer=_analyze, sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(corpus)
        vectors = [c.embedding for c, _ in rows]
        if embeddings.is_enabled() and all(vectors):
            m = np.array([json.loads(v) for v in vectors], dtype=np.float32)
            self.emb = m / np.linalg.norm(m, axis=1, keepdims=True)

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


_cache: dict[int, tuple[int, bool, OrgIndex]] = {}


def get_index(db: Session, org: Organization) -> OrgIndex:
    key = (org.kb_version, embeddings.is_enabled())
    cached = _cache.get(org.id)
    if cached and (cached[0], cached[1]) == key:
        return cached[2]
    from app.db.models import Document

    rows = db.execute(
        select(Chunk, Document.filename)
        .join(Document, Chunk.document_id == Document.id)
        .where(Chunk.org_id == org.id)
        .order_by(Chunk.document_id, Chunk.position)
    ).all()
    index = OrgIndex([(c, f) for c, f in rows])
    _cache[org.id] = (key[0], key[1], index)
    return index


def answer(db: Session, org: Organization, question: str) -> Answer:
    question = question.strip()
    if wants_human(question):
        return Answer(question, HUMAN_REQUEST_MESSAGE, 1.0, True)

    index = get_index(db, org)
    hits, mode = index.search(question, config.TOP_K)
    if not hits:
        return Answer(question, EMPTY_KB_MESSAGE, 0.0, True, mode=mode)

    top = hits[0]
    sources = [{"source": h.source, "section": h.heading, "score": round(h.score, 3)} for h in hits]
    context = "\n\n".join(f"[{h.heading}]\n{h.text}" for h in hits)

    if mode == "semantic":
        confident = top.score >= config.EMBEDDING_THRESHOLD
    else:
        confident = (
            top.score >= config.CONFIDENCE_THRESHOLD
            and _coverage(question, top.heading, top.text) >= config.MIN_COVERAGE
        )
    if not confident:
        return Answer(question, HANDOFF_MESSAGE, top.score, True, sources, context, mode)

    generated = llm.generate(
        SYSTEM_PROMPT.format(org_name=org.name),
        f"CONTEXT:\n{context}\n\nQUESTION: {question}",
    )
    if generated is not None:
        if generated.strip().upper().startswith("UNKNOWN"):
            return Answer(question, HANDOFF_MESSAGE, top.score, True, sources, context, mode)
        return Answer(question, generated, top.score, False, sources, context, mode)
    return Answer(question, _extractive(top.text), top.score, False, sources, context, mode)
