"""Vendor contracts and invoice audits, per business."""

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.core import config
from app.db.models import Contract, InvoiceAudit
from app.db.session import get_db
from app.schemas import AuditStatusIn, ContractIn, InvoiceCheckIn
from app.services import invoice, llm, plans

router = APIRouter(prefix="/api", tags=["invoices"], dependencies=[Depends(plans.require("invoices"))])


def _contract(c: Contract) -> dict:
    return {
        "id": c.id,
        "vendor": c.vendor,
        "rates": json.loads(c.rates),
        "usage": json.loads(c.usage),
        "tolerance": c.tolerance,
        "notes": c.notes,
        "created_at": c.created_at.isoformat(),
    }


def _audit(a: InvoiceAudit, full: bool = False) -> dict:
    d = {
        "id": a.id,
        "created_at": a.created_at.isoformat(),
        "filename": a.filename,
        "vendor": a.vendor,
        "invoice_number": a.invoice_number,
        "billed_total": a.billed_total,
        "potential_savings": a.potential_savings,
        "status": a.status,
        "contract_id": a.contract_id,
    }
    if full:
        d["result"] = json.loads(a.result)
    return d


def _owned_contract(db: Session, cur: Current, contract_id: int) -> Contract:
    c = db.get(Contract, contract_id)
    if not c or c.org_id != cur.org.id:
        raise HTTPException(404, "Contract not found.")
    return c


# ---------------- Contracts ----------------
@router.get("/contracts")
def list_contracts(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Contract).where(Contract.org_id == cur.org.id).order_by(Contract.vendor))
    return [_contract(c) for c in rows]


@router.post("/contracts", status_code=201)
def create_contract(body: ContractIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    c = Contract(
        org_id=cur.org.id,
        vendor=body.vendor.strip(),
        rates=json.dumps({k.strip(): v for k, v in body.rates.items() if k.strip()}),
        usage=json.dumps({k.strip(): v for k, v in body.usage.items() if k.strip()}),
        tolerance=body.tolerance,
        notes=body.notes,
    )
    db.add(c)
    db.commit()
    return _contract(c)


@router.put("/contracts/{contract_id}")
def update_contract(contract_id: int, body: ContractIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    c = _owned_contract(db, cur, contract_id)
    c.vendor = body.vendor.strip()
    c.rates = json.dumps({k.strip(): v for k, v in body.rates.items() if k.strip()})
    c.usage = json.dumps({k.strip(): v for k, v in body.usage.items() if k.strip()})
    c.tolerance, c.notes = body.tolerance, body.notes
    db.commit()
    return _contract(c)


@router.delete("/contracts/{contract_id}", status_code=204)
def delete_contract(contract_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    db.delete(_owned_contract(db, cur, contract_id))
    db.commit()


@router.post("/contracts/sample", status_code=201)
def add_sample_contract(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Adds the sample CDN contract so a new business can try the audit in one click."""
    s = invoice.load_sample_contract()
    return create_contract(
        ContractIn(vendor=s["vendor"], rates=s["rates"], usage=s.get("usage_reported", {}), notes="Sample contract"),
        cur,
        db,
    )


# ---------------- Audits ----------------
def _run_audit(db: Session, cur: Current, text: str, filename: str, contract_id: int | None) -> dict:
    with llm.for_business(cur.org, db):  # counted against this business's AI use
        return _audit_now(db, cur, text, filename, contract_id)


def _audit_now(db: Session, cur: Current, text: str, filename: str, contract_id: int | None) -> dict:
    contracts = db.scalars(select(Contract).where(Contract.org_id == cur.org.id)).all()
    if not contracts:
        raise HTTPException(400, "Add a vendor contract first, so there are agreed prices to check against.")
    if contract_id:
        c = _owned_contract(db, cur, contract_id)
    else:
        parsed = invoice.parse_invoice(text)
        options = [{"id": x.id, "vendor": x.vendor} for x in contracts]
        picked = invoice.pick_contract(text, parsed["vendor"], options)
        if not picked:
            raise HTTPException(
                400,
                "Couldn't tell which vendor this invoice is from. Choose the contract from the list.",
            )
        c = db.get(Contract, picked["id"])

    result = invoice.audit(
        text,
        {
            "vendor": c.vendor,
            "rates": json.loads(c.rates),
            "usage_reported": json.loads(c.usage),
            "tolerance": c.tolerance,
        },
    )
    if "error" in result:
        raise HTTPException(400, result["error"])
    a = InvoiceAudit(
        org_id=cur.org.id,
        contract_id=c.id,
        filename=filename[:300],
        vendor=c.vendor,
        invoice_number=result["invoice_number"][:100],
        billed_total=result["billed_total"],
        potential_savings=result["potential_savings"],
        status=result["status"],
        result=json.dumps(result),
    )
    db.add(a)
    db.commit()
    return {**result, "audit_id": a.id, "contract_vendor": c.vendor}


@router.post("/invoice/check")
def invoice_check(body: InvoiceCheckIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return _run_audit(db, cur, body.text, "pasted text", body.contract_id)


@router.post("/invoice/upload")
async def invoice_upload(
    file: UploadFile = File(...),
    contract_id: int | None = Form(None),
    cur: Current = Depends(admin),
    db: Session = Depends(get_db),
):
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(400, f"File is over {config.MAX_UPLOAD_MB} MB.")
    name = file.filename or "invoice"
    try:
        text = invoice.pdf_to_text(data) if name.lower().endswith(".pdf") else data.decode("utf-8", "ignore")
    except Exception as e:
        raise HTTPException(400, "Could not read this file. Upload a PDF or text invoice.") from e
    return _run_audit(db, cur, text, name, contract_id)


@router.get("/invoice/audits")
def list_audits(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(InvoiceAudit).where(InvoiceAudit.org_id == cur.org.id).order_by(InvoiceAudit.id.desc()).limit(100)
    )
    found = db.scalar(
        select(func.coalesce(func.sum(InvoiceAudit.potential_savings), 0.0)).where(InvoiceAudit.org_id == cur.org.id)
    )
    recovered = db.scalar(
        select(func.coalesce(func.sum(InvoiceAudit.potential_savings), 0.0)).where(
            InvoiceAudit.org_id == cur.org.id, InvoiceAudit.status == "resolved"
        )
    )
    return {
        "audits": [_audit(a) for a in rows],
        "total_found": round(found, 2),
        "total_recovered": round(recovered, 2),
    }


@router.get("/invoice/audits/{audit_id}")
def get_audit(audit_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    a = db.get(InvoiceAudit, audit_id)
    if not a or a.org_id != cur.org.id:
        raise HTTPException(404, "Audit not found.")
    return _audit(a, full=True)


@router.patch("/invoice/audits/{audit_id}")
def set_audit_status(audit_id: int, body: AuditStatusIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Track what happened: disputed with the vendor, resolved (money back), or approved."""
    a = db.get(InvoiceAudit, audit_id)
    if not a or a.org_id != cur.org.id:
        raise HTTPException(404, "Audit not found.")
    a.status = body.status
    db.commit()
    return _audit(a)


@router.get("/invoice/sample")
def invoice_sample(cur: Current = Depends(admin)):
    path = config.TENANTS_DIR / "demo_streaming" / "invoices" / "sample_cdn_invoice.txt"
    return {"text": path.read_text() if path.exists() else ""}
