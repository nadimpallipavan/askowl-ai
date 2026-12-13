from fastapi import APIRouter, File, HTTPException, UploadFile

from app.core import config
from app.schemas import InvoiceRequest
from app.services import invoice

router = APIRouter(prefix="/api/invoice", tags=["invoices"])


@router.get("/sample")
def invoice_sample():
    path = config.tenant_dir() / "invoices" / "sample_cdn_invoice.txt"
    return {"text": path.read_text() if path.exists() else ""}


@router.post("/check")
def invoice_check(body: InvoiceRequest):
    try:
        return invoice.audit(body.text)
    except FileNotFoundError as err:
        raise HTTPException(404, "No contract found for this tenant.") from err


@router.post("/upload")
async def invoice_upload(file: UploadFile = File(...)):
    data = await file.read()
    if file.filename.lower().endswith(".pdf"):
        text = invoice.pdf_to_text(data)
    else:
        text = data.decode("utf-8", "ignore")
    return invoice.audit(text)
