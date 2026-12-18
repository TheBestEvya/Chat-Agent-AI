"""FastAPI app. Run from the project folder:  uvicorn app.main:app --reload

One server for everything: the JSON API under /api, and the two web pages from static/
(chat.html for patients, admin.html for the clinic). Same origin, so no CORS setup.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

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


app = FastAPI(title="Clinic AI Agent", lifespan=lifespan)
app.include_router(router)
# Mounted last, so /api/... routes win; html=True serves static/index.html at "/".
app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
