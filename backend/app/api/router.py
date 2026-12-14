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
    research,
    settings,
    team,
    tickets,
    voice,
)

api_router = APIRouter()
modules = (
    health,
    auth,
    analytics,
    documents,
    assistant,
    public,
    research,
    tickets,
    evals,
    settings,
    invoices,
    team,
    voice,
)
for module in modules:
    api_router.include_router(module.router)
