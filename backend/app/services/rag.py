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
from app.services import embeddings, llm, semantic

# Worded so they're true whether or not someone from the team is free right now.
HANDOFF_MESSAGE = "I'm not completely sure about that one, so I'll pass it to our team so the right person can help."
HUMAN_REQUEST_MESSAGE = "Of course. I'll let our team know you'd like to talk to a person."
EMPTY_KB_MESSAGE = "I don't have any information loaded yet, so I'll pass this to our team."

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
_STOP = ENGLISH_STOP_WORDS | _FILLER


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
    def __init__(self, rows: list[tuple[Chunk, str]], vectors: np.ndarray | None = None):
        self.items = [(c.id, src, c.heading, c.text) for c, src in rows]
        self.vectorizer = None
        self.matrix = None
        self.emb = None
        self.vec = vectors  # local meaning vectors (normalized), one row per item
        if not self.items:
            return
        corpus = [f"{h}\n{h}\n{t}" for _, _, h, t in self.items]
        self.vectorizer = TfidfVectorizer(analyzer=_analyze, sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(corpus)
        vectors = [c.embedding for c, _ in rows]
        if self.vec is None and embeddings.is_enabled() and all(vectors):
            m = np.array([json.loads(v) for v in vectors], dtype=np.float32)
            self.emb = m / np.linalg.norm(m, axis=1, keepdims=True)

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


_cache: dict[int, tuple[tuple, OrgIndex]] = {}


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
    key = (org.kb_version, embeddings.is_enabled(), semantic.available())
    cached = _cache.get(org.id)
    if cached and cached[0] == key:
        return cached[1]
    from app.db.models import Document

    rows = db.execute(
        select(Chunk, Document.filename)
        .join(Document, Chunk.document_id == Document.id)
        .where(Chunk.org_id == org.id)
        .order_by(Chunk.document_id, Chunk.position)
    ).all()
    chunks = [c for c, _ in rows]
    index = OrgIndex([(c, f) for c, f in rows], _meaning_vectors(db, chunks))
    _cache[org.id] = (key, index)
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


def answer(db: Session, org: Organization, question: str) -> Answer:
    question = question.strip()
    if wants_human(question):
        return Answer(question, HUMAN_REQUEST_MESSAGE, 1.0, True)

    index = get_index(db, org)
    if not index.items:
        return Answer(question, EMPTY_KB_MESSAGE, 0.0, True, mode="keyword")
    result = index.hybrid(question)
    if result is not None:
        hits, confident = result[0][: config.TOP_K], result[1]
        mode = "hybrid"
    else:
        hits, mode = index.search(question, config.TOP_K)
        confident = bool(hits) and _confident(index, question, hits[0], mode)
    if not hits:
        return Answer(question, EMPTY_KB_MESSAGE, 0.0, True, mode=mode)

    top = hits[0]
    sources = [{"source": h.source, "section": h.heading, "score": round(h.score, 3)} for h in hits]
    context = "\n\n".join(f"[{h.heading}]\n{h.text}" for h in hits)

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
    offline = _extractive(top.text, question=question)
    return Answer(question, offline, top.score, False, sources, context, mode)
