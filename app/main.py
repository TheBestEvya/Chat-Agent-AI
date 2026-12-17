"""FastAPI app. Run from the project folder:  uvicorn app.main:app --reload"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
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
