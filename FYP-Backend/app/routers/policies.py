"""Policy upload (api.md). KB reviewer only. The ONLY route that can spend OpenAI credits (when LLM_MODE=openai).

POST /policies        multipart: file (PDF), payer, drug    202 {"run_id"}   409 if extraction is off or a run is going
GET  /runs/{run_id}                                         200 Run (the UI polls every 2 seconds until done or failed)
"""
import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import audit, config
from ..db import get_db
from ..errors import ApiError
from ..models import Run, User
from ..security import require
from ..services import extraction as ex

router = APIRouter()
KB = require("kb_reviewer")


@router.post("/policies", status_code=202)
async def upload_policy(file: UploadFile = File(...), payer: str = Form(...), drug: str = Form(...),
                        user: User = Depends(KB), db: Session = Depends(get_db)):
    try:
        base = ex.check_can_start(payer, drug)
    except ex.UploadRefused as e:
        raise ApiError(e.status, e.code, e.message) from e
    data = await file.read()
    if not data.startswith(b"%PDF"):
        raise ApiError(400, "BAD_FILE", "That file is not a PDF.")
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise ApiError(400, "BAD_FILE", f"The PDF is larger than {config.MAX_UPLOAD_MB} MB.")
    if not ex.RUN_LOCK.acquire(blocking=False):
        raise ApiError(409, "RUN_IN_PROGRESS", "Another policy is being extracted. Wait for it to finish, then upload again.")
    try:
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        folder = config.UPLOADS_DIR / "policies"
        folder.mkdir(parents=True, exist_ok=True)
        pdf = folder / f"{run_id}.pdf"
        pdf.write_bytes(data)
        db.add(Run(run_id=run_id, status="queued", progress=0, step="Queued", filename=file.filename or "policy.pdf",
                   payer=payer, drug=drug.strip(), pdf_path=str(pdf), started_by=user.username, mode=config.LLM_MODE))
        audit.write(db, user, "policy.upload", f"{file.filename} -> {base} ({config.LLM_MODE})")
        db.commit()
        ex.start(run_id)                     # the background thread releases RUN_LOCK when it ends
    except Exception:
        ex.RUN_LOCK.release()
        raise
    return JSONResponse({"run_id": run_id}, status_code=202)


@router.get("/runs/{run_id}")
def get_run(run_id: str, _: User = Depends(KB), db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if not run:
        raise ApiError(404, "NOT_FOUND", "No run with that id.")
    return ex.run_out(run)
