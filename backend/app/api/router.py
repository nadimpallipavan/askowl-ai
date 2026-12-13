"""Collects every route module in one place. Add new features here."""

from fastapi import APIRouter

from app.api.routes import (
    analytics,
    assistant,
    auth,
    documents,
    evals,
    health,
    invoices,
    public,
    settings,
    tickets,
    voice,
)

api_router = APIRouter()
for module in (
    health,
    auth,
    analytics,
    documents,
    assistant,
    public,
    tickets,
    evals,
    settings,
    invoices,
    voice,
):
    api_router.include_router(module.router)
