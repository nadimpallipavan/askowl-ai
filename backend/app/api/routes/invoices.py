"""Invoice audit (phase 3 will add per-business contracts; for now uses the sample contract)."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.deps import Current, current
from app.core import config
from app.schemas import InvoiceRequest
from app.services import invoice

router = APIRouter(prefix="/api/invoice", tags=["invoices"])
SAMPLE = config.TENANTS_DIR / "demo_streaming"


def _contract() -> dict:
    import json

    return json.loads((SAMPLE / "contracts" / "cdn_contract.json").read_text())


@router.get("/sample")
def invoice_sample(cur: Current = Depends(current)):
    path = SAMPLE / "invoices" / "sample_cdn_invoice.txt"
    return {"text": path.read_text() if path.exists() else ""}


@router.post("/check")
def invoice_check(body: InvoiceRequest, cur: Current = Depends(current)):
    return invoice.audit(body.text, _contract())


@router.post("/upload")
async def invoice_upload(file: UploadFile = File(...), cur: Current = Depends(current)):
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(400, f"File is over {config.MAX_UPLOAD_MB} MB.")
    name = (file.filename or "").lower()
    text = invoice.pdf_to_text(data) if name.endswith(".pdf") else data.decode("utf-8", "ignore")
    return invoice.audit(text, _contract())
