from __future__ import annotations

from fastapi import FastAPI
from sqlalchemy import text

from . import __version__
from .db import get_engine
from .routers import auth, projects, records, verification


def create_app() -> FastAPI:
    app = FastAPI(
        title="HABITAT Insights server",
        version=__version__,
        description="Publishes survey projects, receives immutable field records, verifies datasets "
        "and issues official exports only after verification.",
    )
    app.include_router(auth.router)
    app.include_router(projects.router)
    app.include_router(records.router)
    app.include_router(verification.router)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "version": __version__}

    return app


app = create_app()
