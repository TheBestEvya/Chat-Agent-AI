"""FastAPI app. Run from the project folder:  uvicorn app.main:app --reload

One server for everything: the JSON API under /api, and the two web pages from static/
(chat.html for patients, admin.html for the clinic). Same origin, so no CORS setup.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from app.api.routes import router
from app.config import BASE_DIR
from app.db.database import connect, init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Make sure the tables exist (does not add data; run `python -m app.db.seed` for that).
    conn = connect()
    try:
        init_db(conn)
    finally:
        conn.close()
    yield


class NoCacheStaticFiles(StaticFiles):
    """Static files the browser must re-check on every load (it still gets a quick
    304 Not Modified when nothing changed), so a rebuilt page or script shows up at once
    instead of a stale cached copy."""

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app = FastAPI(title="Clinic AI Agent", lifespan=lifespan)
app.include_router(router)
# Mounted last, so /api/... routes win; html=True serves static/index.html at "/".
app.mount("/", NoCacheStaticFiles(directory=BASE_DIR / "static", html=True), name="static")
