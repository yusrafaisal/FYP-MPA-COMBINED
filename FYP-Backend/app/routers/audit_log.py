"""Admin only: GET /audit?limit=200 (newest first), GET /audit/verify  (api.md)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import AuditLog, User
from ..security import require

router = APIRouter()


@router.get("/audit")
def list_audit(limit: int = Query(200, ge=1, le=1000), _: User = Depends(require("admin")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit))
    return {"items": [audit.row_out(a) for a in rows]}


@router.get("/audit/verify")
def verify_audit(_: User = Depends(require("admin")), db: Session = Depends(get_db)):
    return audit.verify(db)
