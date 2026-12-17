"""The audit trail (SDS 4.5). Insert only. Each row's hash covers the previous row's hash, so a changed,
inserted or deleted row breaks the chain and /audit/verify finds it.

Call  audit.write(db, user, "evaluation.create", patient_id)  in the same transaction as the change it records.
"""
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuditLog, User
from .timeutil import iso, now

GENESIS = "0" * 64


def _hash(prev_hash: str, at: str, actor: str, role: str, action: str, target: str) -> str:
    body = json.dumps({"at": at, "actor": actor, "role": role, "action": action, "target": target},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)   # canonical JSON (SDS 5.2)
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def write(db: Session, user: User, action: str, target: str) -> None:
    last = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(1).with_for_update()).first()
    prev = last.hash if last else GENESIS
    at = iso(now())
    db.add(AuditLog(at=at, actor=user.username, role=user.role, action=action, target=target or "",
                    prev_hash=prev, hash=_hash(prev, at, user.username, user.role, action, target or "")))


def row_out(a: AuditLog) -> dict:
    return {"id": a.id, "at": a.at, "actor": a.actor, "role": a.role, "action": a.action, "target": a.target,
            "hash": a.hash, "prev_hash": a.prev_hash}


def verify(db: Session) -> dict:
    prev, checked = GENESIS, 0
    for a in db.scalars(select(AuditLog).order_by(AuditLog.id)):
        checked += 1
        if a.prev_hash != prev or a.hash != _hash(prev, a.at, a.actor, a.role, a.action, a.target):
            return {"ok": False, "checked": checked, "first_bad_id": a.id}
        prev = a.hash
    return {"ok": True, "checked": checked, "first_bad_id": None}
