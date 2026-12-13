"""Collects every route module in one place. Add new features here."""

from fastapi import APIRouter

from app.api.routes import assistant, evals, health, invoices, tickets, voice

api_router = APIRouter()
for module in (health, assistant, tickets, evals, invoices, voice):
    api_router.include_router(module.router)
