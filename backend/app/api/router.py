"""Collects every route module in one place. Add new features here."""

from fastapi import APIRouter

from app.api.routes import (
    analytics,
    assistant,
    auth,
    billing,
    booking,
    calls,
    chats,
    developer,
    documents,
    evals,
    health,
    hq,
    inbox,
    invoices,
    numbers,
    public,
    push,
    research,
    saved_replies,
    settings,
    spam,
    team,
    tickets,
    voice,
    webhooks,
)

api_router = APIRouter()
modules = (
    health,
    auth,
    booking,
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
    webhooks,
    chats,
    inbox,
    saved_replies,
    push,
    calls,
    spam,
    billing,
    developer,
    numbers,
    hq,
)
for module in modules:
    api_router.include_router(module.router)
