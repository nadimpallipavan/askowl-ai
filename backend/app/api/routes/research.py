import json
import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.core import config
from app.db.models import Document, ResearchReport
from app.db.session import get_db
from app.schemas import ResearchIn
from app.services import documents, llm, plans, research

router = APIRouter(prefix="/api/research", tags=["research"], dependencies=[Depends(plans.require("research"))])


def _out(r: ResearchReport, full: bool = True) -> dict:
    d = {
        "id": r.id,
        "created_at": r.created_at.isoformat(),
        "question": r.question,
        "mode": r.mode,
        "saved_document_id": r.saved_document_id,
        "sources": json.loads(r.sources),
    }
    if full:
        d["markdown"] = r.markdown
    return d


def _owned(db: Session, cur: Current, report_id: int) -> ResearchReport:
    r = db.get(ResearchReport, report_id)
    if not r or r.org_id != cur.org.id:
        raise HTTPException(404, "Report not found.")
    return r


@router.get("/capabilities")
def capabilities(cur: Current = Depends(admin)):
    web = config.LLM_PROVIDER == "anthropic" and bool(config.ANTHROPIC_API_KEY)
    return {
        "web_search": web,
        "ai_writing": llm.is_enabled(),
        "max_links": config.RESEARCH_MAX_LINKS,
        "max_searches": config.RESEARCH_MAX_SEARCHES,
    }


@router.post("", status_code=201)
def create(body: ResearchIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Research a question from up to 5 links (or the web, with an Anthropic key)."""
    try:
        with llm.for_business(cur.org, db):  # counted against this business's AI use
            rep = research.run(body.question, cur.org.name, body.urls)
    except research.FetchError as e:
        raise HTTPException(400, str(e)) from e
    r = ResearchReport(
        org_id=cur.org.id,
        question=rep.question,
        mode=rep.mode,
        markdown=rep.markdown,
        sources=json.dumps(rep.sources),
    )
    db.add(r)
    db.commit()
    return _out(r)


@router.get("")
def list_reports(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ResearchReport).where(ResearchReport.org_id == cur.org.id).order_by(ResearchReport.id.desc()).limit(50)
    )
    return [_out(r, full=False) for r in rows]


@router.get("/{report_id}")
def get_report(report_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return _out(_owned(db, cur, report_id))


@router.delete("/{report_id}", status_code=204)
def delete_report(report_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    db.delete(_owned(db, cur, report_id))
    db.commit()


@router.post("/{report_id}/save")
def save_to_knowledge_base(report_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Add the report to the knowledge base so the assistant can answer from it."""
    r = _owned(db, cur, report_id)
    if r.saved_document_id and db.get(Document, r.saved_document_id):
        raise HTTPException(409, "This report is already in your knowledge base.")
    srcs = "\n".join(f"- [{s['n']}] {s.get('title') or s['url']}: {s['url']}" for s in json.loads(r.sources))
    # Source markers like [1] help on screen but clutter assistant answers; keep sources at the end.
    body = re.sub(r"\s*\[\d{1,2}\]", "", r.markdown)
    body = "\n".join(ln for ln in body.splitlines() if not ln.startswith("_Key sentences"))
    text = f"{body}\n\n## Sources\n{srcs}\n"
    if not text.lstrip().startswith("# "):
        text = f"# {r.question}\n\n{text}"
    name = f"Research - {r.question.rstrip('?')[:80]}.md"
    doc = documents.add_document(db, cur.org, name, text.encode(), "text/markdown")
    r.saved_document_id = doc.id
    db.commit()
    return {"document_id": doc.id, "filename": doc.filename}
