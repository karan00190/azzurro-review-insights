"""FastAPI entry point for read-only review reporting."""

import logging
import os
import sqlite3
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from src.api.routes import router
from src.storage.db import DEFAULT_DB

LOGGER = logging.getLogger(__name__)


def create_app(database: Path | None = None) -> FastAPI:
    """Build the app against an initialized database without making any writes."""
    app = FastAPI(title="Azzurro Review Insights", version="0.1.0")
    app.state.database = (
        database
        if database is not None
        else Path(os.getenv("AZZURRO_DB_PATH", str(DEFAULT_DB)))
    )
    app.include_router(router)
    app.mount(
        "/",
        StaticFiles(directory=Path(__file__).resolve().parents[1] / "web", html=True),
        name="dashboard",
    )

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, exc: sqlite3.Error) -> JSONResponse:
        LOGGER.warning("Database read failed for %s: %s", request.url.path, exc)
        return JSONResponse(
            status_code=503,
            content={"detail": "Review data is temporarily unavailable"},
        )

    return app


app = create_app()
