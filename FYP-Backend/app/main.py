"""The backend. Start it from the FYP-Backend folder:   uvicorn app.main:app --reload --port 8000

Step 1: settings, database tables, error format, CORS, /health.
Step 2: login, roles, users, audit log.
Steps 3-4: rule records, review items, approve.
Step 5: patients (loaded from PATIENTS_DIR on start, plus POST /patients/import).
Step 6: evaluations (Sakina's matcher, no AI).
Step 8: policy upload (Yusra's Phase 1 + Sakina's sorter), new versions used only after approval.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect

from . import config, errors
from .db import SessionLocal, engine, init_db
from .routers import audit_log, auth, evaluations, pa_requests, patients, policies, records, review_chat, users
from .seed import run_all as seed_all

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    with SessionLocal() as db:
        seed_all(db)
    yield


app = FastAPI(title="PA Assistant backend", version="0.1.0", lifespan=lifespan)
errors.install(app)

# The UI runs on another port, so the browser needs permission to call us and send the login cookie.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.UI_ORIGIN],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(audit_log.router)
app.include_router(records.router)
app.include_router(patients.router)
app.include_router(evaluations.router)
app.include_router(policies.router)
app.include_router(pa_requests.router)
app.include_router(review_chat.router)


@app.get("/health")
def health():
    """Quick self-check: are the other folders where we expect them, and do the tables exist?"""
    folders = {name: {"path": str(p), "found": p.exists()} for name, p in {
        "phase1_repo": config.PHASE1_DIR, "matcher_repo": config.MATCHER_DIR, "patients": config.PATIENTS_DIR,
    }.items()}
    return {"ok": all(f["found"] for f in folders.values()), "folders": folders,
            "database": config.DATABASE_URL, "tables": sorted(inspect(engine).get_table_names()),
            "llm_mode": config.LLM_MODE}

