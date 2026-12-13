"""RAG brain: load a tenant's documents, split them into chunks, retrieve the best
matches for a question, and answer only from those chunks.

Retrieval uses TF-IDF so the demo runs offline with no API keys. Swap in embeddings
+ a vector DB (pgvector / Qdrant) later without changing the public functions."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.core import config
from app.services import llm


@dataclass
class Chunk:
    id: int
    source: str
    heading: str
    text: str


@dataclass
class Answer:
    question: str
    answer: str
    confidence: float
    handoff: bool
    sources: list = field(default_factory=list)
    context: str = ""

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "confidence": round(self.confidence, 3),
            "handoff": self.handoff,
            "sources": self.sources,
        }


HANDOFF_MESSAGE = (
    "I'm not completely sure about that one, so I'll connect you with a member of our team who can help."
)

HUMAN_REQUEST_MESSAGE = "Of course. I'm connecting you with a member of our team now."

_HUMAN_PATTERNS = re.compile(
    r"\b(human|real person|live person|agent|representative|operator|speak to (someone|somebody|a person)"
    r"|talk to (someone|somebody|a person)|manager|supervisor)\b"
    r"|\b(angry|furious|ridiculous|unacceptable|lawyer|sue)\b",
    re.I,
)


def wants_human(text: str) -> bool:
    """Caller asked for a person, or sounds upset: always hand off."""
    return bool(_HUMAN_PATTERNS.search(text or ""))


SYSTEM_PROMPT = """You are {brand}, a friendly customer-support assistant for {tenant_name}.
Answer ONLY with facts from the CONTEXT. Keep it short and clear, as if speaking on the phone
(max 4 sentences or a short numbered list of steps).
If the CONTEXT does not contain the answer, reply with exactly: UNKNOWN"""


_TOKEN = re.compile(r"[a-z0-9]+")


def _stem(word: str) -> str:
    """Tiny stemmer so 'costs'/'cost', 'parking'/'park', 'visits'/'visit' match."""
    for suffix in ("ing", "ed", "s"):
        if len(word) > 4 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _analyze(text: str) -> list[str]:
    tokens = [_stem(t) for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in ENGLISH_STOP_WORDS]
    return tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:], strict=False)]


def _coverage(question: str, chunk: "Chunk") -> float:
    """Share of the question's key words found in the matched section. One shared word
    ('book' in 'book me a flight') is not enough to answer confidently."""
    q_words = {t for t in _analyze(question) if " " not in t}
    if not q_words:
        return 0.0
    c_words = {t for t in _analyze(f"{chunk.heading} {chunk.text}") if " " not in t}
    return len(q_words & c_words) / len(q_words)


def _split_markdown(path: Path, start_id: int) -> list[Chunk]:
    """One chunk per '## ' section, prefixed with the document title for context."""
    raw = path.read_text(encoding="utf-8")
    title_match = re.search(r"^# (.+)$", raw, flags=re.M)
    title = title_match.group(1).strip() if title_match else path.stem
    sections = re.split(r"^## ", raw, flags=re.M)
    chunks = []
    for sec in sections[1:]:
        heading, _, body = sec.partition("\n")
        body = body.strip()
        if body:
            chunks.append(Chunk(start_id + len(chunks), path.name, f"{title} > {heading.strip()}", body))
    if not chunks:  # document without sections
        chunks.append(Chunk(start_id, path.name, title, raw.strip()))
    return chunks


class KnowledgeBase:
    def __init__(self, tenant: str | None = None):
        self.tenant = tenant or config.TENANT
        self.dir = config.tenant_dir(self.tenant) / "kb"
        self.tenant_name = self._read_tenant_name()
        self.chunks: list[Chunk] = []
        self.reload()

    def _read_tenant_name(self) -> str:
        name_file = config.tenant_dir(self.tenant) / "name.txt"
        return name_file.read_text().strip() if name_file.exists() else self.tenant

    def reload(self) -> None:
        self.chunks = []
        for path in sorted(self.dir.glob("*.md")):
            self.chunks.extend(_split_markdown(path, len(self.chunks)))
        if not self.chunks:
            raise RuntimeError(f"No .md documents found in {self.dir}")
        corpus = [f"{c.heading}\n{c.heading}\n{c.text}" for c in self.chunks]  # heading weighted x2
        self.vectorizer = TfidfVectorizer(analyzer=_analyze, sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(corpus)

    def retrieve(self, question: str, k: int | None = None) -> list[tuple[Chunk, float]]:
        k = k or config.TOP_K
        scores = cosine_similarity(self.vectorizer.transform([question]), self.matrix)[0]
        ranked = scores.argsort()[::-1][:k]
        return [(self.chunks[i], float(scores[i])) for i in ranked]

    def answer(self, question: str) -> Answer:
        if wants_human(question):
            return Answer(question, HUMAN_REQUEST_MESSAGE, 1.0, True, [], "")
        hits = self.retrieve(question)
        top_score = hits[0][1] if hits else 0.0
        sources = [{"source": c.source, "section": c.heading, "score": round(s, 3)} for c, s in hits]
        context = "\n\n".join(f"[{c.heading}]\n{c.text}" for c, _ in hits)

        coverage = _coverage(question, hits[0][0]) if hits else 0.0
        if top_score < config.CONFIDENCE_THRESHOLD or coverage < config.MIN_COVERAGE:
            return Answer(question, HANDOFF_MESSAGE, top_score, True, sources, context)

        generated = llm.generate(
            SYSTEM_PROMPT.format(brand=config.BRAND_NAME, tenant_name=self.tenant_name),
            f"CONTEXT:\n{context}\n\nQUESTION: {question}",
        )
        if generated is not None:
            if generated.strip().upper().startswith("UNKNOWN"):
                return Answer(question, HANDOFF_MESSAGE, top_score, True, sources, context)
            return Answer(question, generated, top_score, False, sources, context)

        # Offline mode: read back the best-matching section, trimmed for the phone.
        return Answer(question, _extractive(hits[0][0].text), top_score, False, sources, context)


def _extractive(text: str, max_chars: int = 600) -> str:
    lines = [ln.strip("-* ").strip() for ln in text.splitlines() if ln.strip()]
    out = ""
    for ln in lines:
        if len(out) + len(ln) > max_chars:
            break
        out += ln + (" " if ln.endswith((".", ":", "?", "!")) else ". ")
    return out.strip() or text[:max_chars]


_kb_cache: dict[str, KnowledgeBase] = {}


def get_kb(tenant: str | None = None) -> KnowledgeBase:
    key = tenant or config.TENANT
    if key not in _kb_cache:
        _kb_cache[key] = KnowledgeBase(key)
    return _kb_cache[key]
