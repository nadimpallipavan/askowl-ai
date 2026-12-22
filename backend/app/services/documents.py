"""Add / remove a business's documents."""

import json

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
