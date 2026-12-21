"""Application entry point.

Development:  uvicorn app.main:app --reload --port 8000   (run inside backend/)
API docs:     http://localhost:8000/docs
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core import config
from app.db.session import SessionLocal, init_db
from app.version import VERSION

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    if config.SEED_DEMO:
        from app.services.orgs import seed_demo

        with SessionLocal() as db:
            seed_demo(db)
    if config.APP_ENV == "production" and config.SECRET_KEY.startswith("dev-only"):
        raise RuntimeError("Set SECRET_KEY in production.")
    from sqlalchemy import select

    from app.db import session as db_session
    from app.db.models import Organization
    from app.services import semantic, site_faq, site_import, translate

    with db_session.SessionLocal() as db:
        site_import.expire_stale(db)  # imports cut off by a restart
        try:
            site_faq.sync(db)  # AskOwl's own FAQ for the homepage chatbot (DEMO_BUSINESS)
        except Exception:  # noqa: BLE001 - never stop the app over the FAQ
            logging.getLogger(__name__).exception("Could not update the AskOwl FAQ")
        spanish = db.scalar(select(Organization.id).where(Organization.languages.like("%es%")).limit(1))

    semantic.warm_up()  # load the meaning-search models in the background
    if spanish:
        translate.warm_up()  # a business answers in Spanish: load the translators too
    hourly = asyncio.create_task(_hourly())
    minutely = asyncio.create_task(_every_minute())
    yield
    hourly.cancel()
    minutely.cancel()


async def _hourly() -> None:
    """Background chores, once an hour: release the numbers of businesses that stopped paying,
    and record today's numbers for AskOwl HQ's trend lines."""
    from app.services import hq, numbers

    def run() -> None:
        with SessionLocal() as db:
            if numbers.enabled():
                done = numbers.sweep(db)
                if any(done.values()):
                    log.info("phone numbers: %s", done)
            hq.snapshot(db)
            from app.services import channels, files

            files.sweep(db)  # chat photos and PDFs older than 90 days
            channels.sweep(db)

    await asyncio.sleep(300)  # let the server settle after a restart
    while True:
        try:
            await asyncio.to_thread(run)
        except Exception:  # never let a chore stop the loop
            log.exception("hourly chores failed")
        await asyncio.sleep(3600)


async def _every_minute() -> None:
    """Customers waiting too long for the team: move them to someone free and tell the owner (routing.check_late).
    Both server workers run this; each late moment is claimed in the database, so it's handled once."""
    from app.services import notifications, routing

    def run() -> None:
        with SessionLocal() as db:
            routing.check_late(db)
            notifications.send_daily_summaries(db)  # once a day per business, after 8 am its time
            notifications.send_reminders(db)  # the day-before booking reminders
            notifications.send_trial_emails(db)  # day 3 setup, 3 days left, trial ended

    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.to_thread(run)
        except Exception:  # never let a chore stop the loop
            log.exception("late-reply check failed")
        await asyncio.sleep(60)


class FrontendFiles(StaticFiles):
    """The web app and chat widget. Browsers must check for a newer copy every time ("no-cache"),
    so an update reaches everyone at once, including visitors on customers' websites. Unchanged
    files are answered with a tiny "304 Not Modified", so this costs almost nothing."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app() -> FastAPI:
    production = config.APP_ENV == "production"
    app = FastAPI(
        title=f"{config.BRAND_NAME} API",
        version=VERSION,
        description="Multi-business AI assistant: documents, chat widget, voice line, tickets, evals.",
        lifespan=lifespan,
        # The interactive API pages are for development; in production they'd hand out a map of every endpoint.
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    # The widget runs on customers' own websites, so the public endpoints must accept any origin.
    # Logged-in endpoints use a Bearer token (not cookies), so this does not expose accounts.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    from app.api.v1 import create_v1

    app.mount("/v1", create_v1())  # the public developer API (its own spec at /v1/openapi.json)
    if config.FRONTEND_DIR.exists():
        app.mount("/", FrontendFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
    return app


app = create_app()
