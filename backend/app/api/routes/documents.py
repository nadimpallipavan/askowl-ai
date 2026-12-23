from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.core import config
from app.db.models import Chunk, Document, SiteImport
from app.db.session import get_db
from app.schemas import QuickAnswerIn, SiteImportIn
from app.services import documents, ingest, plans, site_import

router = APIRouter(prefix="/api/documents", tags=["knowledge base"])


def _doc(d: Document) -> dict:
    return {
        "id": d.id,
        "filename": d.filename,
        "chars": d.chars,
        "chunk_count": d.chunk_count,
        "source_url": d.source_url,
        "removed": d.removed or "",
        "internal": bool(d.internal),
        "tips": [t for t in (d.tips or "").split("\n") if t],
        "created_at": d.created_at.isoformat(),
    }


@router.get("")
def list_documents(cur: Current = Depends(current), db: Session = Depends(get_db)):
    rows = db.scalars(select(Document).where(Document.org_id == cur.org.id).order_by(Document.id.desc()))
    return [_doc(d) for d in rows]


@router.post("", status_code=201)
async def upload(files: list[UploadFile] = File(...), cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Upload one or more PDF, Word, Markdown, text, HTML or CSV files."""
    added, errors = [], []
    for f in files:
        data = await f.read()
        if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
            errors.append({"filename": f.filename, "error": f"File is over {config.MAX_UPLOAD_MB} MB."})
            continue
        try:
            doc = documents.add_document(db, cur.org, f.filename or "upload.txt", data, f.content_type or "")
            added.append(_doc(doc))
        except (ingest.UnsupportedFileError, documents.EmptyDocumentError) as e:
            db.rollback()
            errors.append({"filename": f.filename, "error": str(e)})
        except Exception as e:  # corrupt file etc.
            db.rollback()
            errors.append({"filename": f.filename, "error": f"Could not read this file ({type(e).__name__})."})
    if not added and errors:
        raise HTTPException(400, errors[0]["error"])
    return {"added": added, "errors": errors}


@router.post("/quick-answer", status_code=201)
def quick_answer(body: QuickAnswerIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Answer a question the AI couldn't: saved to the knowledge base and used immediately."""
    doc, closed = documents.add_quick_answer(db, cur.org, body.question, body.answer, actor=cur.user)
    return {"document": _doc(doc), "tickets_closed": closed}


@router.get("/{doc_id}/chunks")
def chunks(doc_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc or doc.org_id != cur.org.id:
        raise HTTPException(404, "Document not found.")
    rows = db.scalars(select(Chunk).where(Chunk.document_id == doc.id).order_by(Chunk.position))
    return [{"heading": c.heading, "text": c.text} for c in rows]


class DocumentUpdate(BaseModel):
    internal: bool


@router.patch("/{doc_id}")
def update(doc_id: int, body: DocumentUpdate, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Make a document team only (the assistant never uses it with customers), or available again."""
    doc = db.get(Document, doc_id)
    if not doc or doc.org_id != cur.org.id:
        raise HTTPException(404, "Document not found.")
    return _doc(documents.set_internal(db, cur.org, doc, body.internal))


@router.delete("/{doc_id}", status_code=204)
def delete(doc_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc or doc.org_id != cur.org.id:
        raise HTTPException(404, "Document not found.")
    documents.delete_document(db, cur.org, doc)


# ---------------- Import from your website ----------------
@router.post("/import-site", status_code=202)
def import_site(body: SiteImportIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Start reading the business's website into the knowledge base (runs in the background)."""
    try:
        job = site_import.start(db, cur.org, body.url, plans.max_pages(cur.org, body.max_pages))
    except site_import.SiteImportError as e:
        raise HTTPException(400, str(e)) from e
    db.refresh(job)
    return site_import.to_dict(job)


@router.get("/imports")
def list_imports(cur: Current = Depends(current), db: Session = Depends(get_db)):
    site_import.expire_stale(db, cur.org.id)
    rows = db.scalars(select(SiteImport).where(SiteImport.org_id == cur.org.id).order_by(SiteImport.id.desc()).limit(5))
    return [site_import.to_dict(j) for j in rows]


@router.get("/imports/{job_id}")
def get_import(job_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    site_import.expire_stale(db, cur.org.id)
    job = db.get(SiteImport, job_id)
    if not job or job.org_id != cur.org.id:
        raise HTTPException(404, "Not found.")
    return site_import.to_dict(job, with_details=True)
