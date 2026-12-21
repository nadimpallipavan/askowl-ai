"""Opening a photo or PDF sent in a chat. The link's random token is the key, like a private link."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services import files

router = APIRouter(prefix="/api/files", tags=["chat files"])


@router.get("/{token}")
def open_file(token: str, download: bool = False, db: Session = Depends(get_db)):
    f = files.by_token(db, token)
    if not f:
        raise HTTPException(404, "This file isn't available any more.")
    inline = f.mime in files.IMAGE_TYPES and not download  # PDFs always download: nothing runs in our page
    return Response(
        f.data,
        media_type=f.mime,
        headers={
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{f.name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
            "Cache-Control": "private, max-age=86400",
            "Referrer-Policy": "no-referrer",
        },
    )
