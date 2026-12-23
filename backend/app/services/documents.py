"""Add / remove a business's documents."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Document, Organization
from app.services import embeddings, ingest, privacy, semantic


class EmptyDocumentError(ValueError):
    pass


def add_document(db: Session, org: Organization, filename: str, data: bytes, content_type: str = "") -> Document:
    return add_text(db, org, filename, ingest.extract_text(filename, data), content_type)


def add_text(
    db: Session, org: Organization, filename: str, text: str, content_type: str = "", source_url: str = ""
) -> Document:
    """Store already-extracted text (Markdown-style headings split it into sections). Private details
    (card numbers, passwords, secret keys…) are removed first: see privacy.py."""
    text, found = privacy.scrub(text)
    pieces = ingest.chunk(filename, text)
    if not pieces:
        raise EmptyDocumentError("No readable text found. Scanned PDFs need OCR first.")
    tips = quality_tips(db, org, filename, text, pieces, source_url)

    vectors = embeddings.embed([f"{p.heading}\n{p.text}" for p in pieces])
    meaning = semantic.embed_docs([f"{p.heading}\n{p.text}" for p in pieces]) if semantic.available() else None
    doc = Document(
        org_id=org.id,
        filename=filename,
        content_type=content_type,
        chars=len(text),
        chunk_count=len(pieces),
        source_url=source_url,
        removed=privacy.summary(found),
        tips="\n".join(tips),
    )
    db.add(doc)
    db.flush()
    for i, p in enumerate(pieces):
        db.add(
            Chunk(
                org_id=org.id,
                document_id=doc.id,
                position=i,
                heading=p.heading[:400],
                text=p.text,
                embedding=json.dumps(vectors[i]) if vectors else None,
                semantic_vec=semantic.pack(meaning[i]) if meaning is not None else "",
            )
        )
    org.kb_version += 1
    db.commit()
    db.refresh(doc)
    return doc


def quality_tips(db: Session, org: Organization, filename: str, text: str, pieces, source_url: str = "") -> list[str]:
    """Plain suggestions that make the assistant answer better from this document (website pages excluded)."""
    if source_url or filename.startswith("Quick answer - "):
        return []
    tips = []
    letters = sum(ch.isalpha() for ch in text)
    visible = sum(not ch.isspace() for ch in text) or 1
    sections = sum(" > " in p.heading for p in pieces)
    if letters / visible < 0.55:
        tips.append("Some of this text looks scrambled (common with scanned or designed PDFs). Check a few answers "
                    "in Try it; if they're wrong, upload a Word or text version instead.")  # fmt: skip
    if len(text) < 80:
        tips.append("This document is very short. Add the details customers ask about, like prices, times and "
                    "what's included.")  # fmt: skip
    elif sections == 0 and len(text) > 1500:
        tips.append("Add headings for each topic (in Word use Heading styles; in text start a line with ## , like "
                    "## Prices or ## Cancellation policy). Each topic is then found on its own and answers get "
                    "more precise.")  # fmt: skip
    same = db.scalar(select(func.count(Document.id)).where(Document.org_id == org.id, Document.filename == filename))
    if same:
        tips.append("You already have a document with this name. Remove the older one so the assistant never "
                    "sees two versions that disagree.")  # fmt: skip
    return tips


def set_internal(db: Session, org: Organization, doc: Document, internal: bool) -> Document:
    """Team only (internal=True): kept for the team, never used in answers to customers."""
    doc.internal = bool(internal)
    org.kb_version += 1
    db.commit()
    db.refresh(doc)
    return doc


def delete_document(db: Session, org: Organization, doc: Document) -> None:
    db.delete(doc)
    org.kb_version += 1
    db.commit()


def add_quick_answer(db: Session, org: Organization, question: str, answer: str, actor=None) -> tuple[Document, int]:
    """Save an owner-written answer as a small document (so the AI uses it immediately) and close
    the open handoff tickets that asked the same question. Returns (document, tickets_closed)."""
    from sqlalchemy import select

    from app.db.models import Ticket
    from app.services.analytics import _key

    question, answer = question.strip(), answer.strip()
    title = question.rstrip("?").strip()[:120]
    text = f"# Quick answers\n\n## {question}\n{answer}\n"
    doc = add_document(db, org, f"Quick answer - {title}.md", text.encode(), "text/markdown")

    from app.services import learn

    learn.settle_same_question(db, org, question)
    key, closed = _key(question), 0
    for t in db.scalars(select(Ticket).where(Ticket.org_id == org.id, Ticket.status == "handoff")).all():
        if _key(t.question) == key:
            note = "Answered by adding a quick answer to the knowledge base."
            if actor is not None:
                from app.services import tickets

                tickets.set_status(db, actor, t, "closed", note)
            else:
                t.status, t.note = "closed", note
            closed += 1
    db.commit()
    return doc, closed
