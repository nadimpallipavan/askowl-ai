"""Application entry point.

Development:  uvicorn app.main:app --reload --port 8000   (run inside backend/)
API docs:     http://localhost:8000/docs
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core import config


def create_app() -> FastAPI:
    app = FastAPI(
        title=f"{config.BRAND_NAME} API",
        version="0.2.0",
        description="RAG assistant, voice receptionist, tickets, evaluations and invoice auditing.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)

    # Single-server mode: also serve the frontend at "/" so one command runs the whole demo.
    if config.FRONTEND_DIR.exists():
        app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
    return app


app = create_app()
