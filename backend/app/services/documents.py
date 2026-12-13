"""Add / remove a business's documents."""

import json

from sqlalchemy.orm import Session

from app.db.models import Chunk, Document, Organization
from app.services import embeddings, ingest


class EmptyDocumentError(ValueError):
    pass


def add_document(
    db: Session, org: Organization, filename: str, data: bytes, content_type: str = ""
) -> Document:
    text = ingest.extract_text(filename, data)
    pieces = ingest.chunk(filename, text)
    if not pieces:
        raise EmptyDocumentError("No readable text found. Scanned PDFs need OCR first.")

    vectors = embeddings.embed([f"{p.heading}\n{p.text}" for p in pieces])
    doc = Document(
        org_id=org.id,
        filename=filename,
        content_type=content_type,
        chars=len(text),
        chunk_count=len(pieces),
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
            )
        )
    org.kb_version += 1
    db.commit()
    db.refresh(doc)
    return doc


def delete_document(db: Session, org: Organization, doc: Document) -> None:
    db.delete(doc)
    org.kb_version += 1
    db.commit()
