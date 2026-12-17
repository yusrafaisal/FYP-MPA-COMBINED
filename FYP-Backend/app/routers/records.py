"""Rule records and the KB review queue (api.md).

GET  /rule-records                      kb_reviewer, clinic_staff (read)   ?status=draft|active
GET  /rule-records/{id}                 kb_reviewer, clinic_staff (read)
GET  /rule-records/{id}/pdf             kb_reviewer, clinic_staff          the payer PDF, shown in the browser
POST /rule-records/{id}/approve         kb_reviewer                        409 while a blocking item is open, or any item was rejected.
                                                                           With corrections: saves a NEW version with them applied
GET  /review-items                      kb_reviewer                        ?record_id=&status=open|decided&group=check_pdf|needs_decision|note
GET  /review-items/{id}                 kb_reviewer
POST /review-items/{id}/decision        kb_reviewer
"""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..errors import ApiError
from ..models import ReviewItem, RuleRecord, User
from ..security import require
from ..services import corrections as corr
from ..services import records as svc
from ..timeutil import iso, now

router = APIRouter()
READERS = ("kb_reviewer", "clinic_staff")
CHECKS = ["diagnosis", "age", "prescriber_specialty", "prior_therapy", "current_therapy", "no_concurrent_drug",
          "lab_threshold", "event_count", "procedure", "dosing", "response", "attestation", "other"]


def _record(db: Session, record_id: str) -> RuleRecord:
    r = db.get(RuleRecord, record_id)
    if not r:
        raise ApiError(404, "NOT_FOUND", f"No rule record called {record_id}.")
    return r


def _item(db: Session, item_id: str) -> ReviewItem:
    it = db.get(ReviewItem, item_id)
    if not it:
        raise ApiError(404, "NOT_FOUND", "No review item with that id.")
    return it


# ------------------------------------------------------------------ rule records
@router.get("/rule-records")
def list_records(status: Literal["draft", "active"] | None = None, _: User = Depends(require(*READERS)),
                 db: Session = Depends(get_db)):
    q = select(RuleRecord).order_by(RuleRecord.record_id)
    if status:
        q = q.where(RuleRecord.status == status)
    states, with_pts = svc.review_states(db), svc.records_with_patients(db)
    empty = svc.review_state(db, "")
    return {"items": [svc.summary_out(r, states.get(r.record_id, empty), r.record_id in with_pts) for r in db.scalars(q)]}


@router.get("/rule-records/{record_id}")
def get_record(record_id: str, _: User = Depends(require(*READERS)), db: Session = Depends(get_db)):
    r = _record(db, record_id)
    items = list(db.scalars(select(ReviewItem).where(ReviewItem.record_id == record_id)))
    return svc.detail_out(r, items, svc.review_state(db, record_id))


@router.get("/rule-records/{record_id}/pdf")
def get_pdf(record_id: str, _: User = Depends(require(*READERS)), db: Session = Depends(get_db)):
    r = _record(db, record_id)
    if not r.pdf_path or not Path(r.pdf_path).is_file():
        raise ApiError(404, "NOT_FOUND", "The policy PDF for this record is not on the server.")
    # inline = the browser shows it; the UI adds #page=N to jump to a page
    return FileResponse(r.pdf_path, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{record_id}.pdf"'})


class ApproveBody(BaseModel):
    note: str | None = None


@router.post("/rule-records/{record_id}/approve")
def approve_record(record_id: str, body: ApproveBody | None = None, user: User = Depends(require("kb_reviewer")),
                   db: Session = Depends(get_db)):
    r = _record(db, record_id)
    if r.approved_into:
        raise ApiError(409, "ALREADY_APPROVED", f"This version was already approved with corrections as {r.approved_into}.")
    st = svc.review_state(db, record_id)
    if st["rejected"]:      # decided with Hamayel: a rejected item means this version is wrong; upload the policy again
        raise ApiError(409, "REJECTED_ITEMS", st["blocked_because"])
    if st["blocking_open"]:  # notes (Phase 1 warnings only) do not block
        raise ApiError(409, "OPEN_REVIEW_ITEMS", st["blocked_because"])
    items = list(db.scalars(select(ReviewItem).where(ReviewItem.record_id == record_id)))
    fixes = [it for it in items if it.decision == "correct"]
    reviewed = record_id
    if fixes:   # SDS step 11: the corrections go into a NEW version; the reviewed one stays as it was
        r = corr.make_version(db, r, items, user)
        record_id = r.record_id
    if r.status != "active" or not r.in_use:
        r.status, r.approved_by, r.approved_at = "active", r.approved_by if fixes else user.username, r.approved_at if fixes else now()
        # this version becomes the one patient checks use; other versions of the same drug + payer + plan are kept
        base = r.base_id or record_id
        others = list(db.scalars(select(RuleRecord).where(RuleRecord.base_id == base, RuleRecord.record_id != record_id,
                                                         RuleRecord.in_use)))
        for o in others:
            o.in_use = False
        r.in_use = True
        db.flush()
        moved = 0
        if others:      # patients pointing at the old version move to this one (their past results keep the old one)
            from ..services.patients import _records, repick_all
            moved = repick_all(db, _records(db))
        note = f" (now in use instead of {', '.join(o.record_id for o in others)}; {moved} patient(s) moved)" if others else ""
        if fixes:
            note = f" ({len(fixes)} correction(s) from {reviewed} applied)" + note
        audit.write(db, user, "rule_record.approve", record_id + note)
        db.commit()
    return {"record_id": record_id, "status": "active", "approved_by": r.approved_by, "approved_at": iso(r.approved_at),
            "reviewed_record_id": reviewed, "corrections_applied": len(fixes)}


# ------------------------------------------------------------------ review items
@router.get("/review-items")
def list_items(record_id: str | None = None, status: Literal["open", "decided"] | None = None,
               group: Literal["check_pdf", "needs_decision", "note"] | None = None, include_hidden: bool = False,
               _: User = Depends(require("kb_reviewer")), db: Session = Depends(get_db)):
    q = select(ReviewItem).order_by(ReviewItem.record_id, ReviewItem.criterion_key)
    if record_id:
        q = q.where(ReviewItem.record_id == record_id)
    if status:
        q = q.where(ReviewItem.status == status)
    out = [svc.item_out(it) for it in db.scalars(q)]
    if group:
        out = [o for o in out if o["group"] == group]
    elif not include_hidden:      # the queue shows only what a reviewer can act on; notes and out-of-scope flags need ?include_hidden=true
        out = [o for o in out if not o["hidden"]]
    return {"items": sorted(out, key=svc.item_sort_key)}


@router.get("/review-items/{item_id}")
def get_item(item_id: str, _: User = Depends(require("kb_reviewer")), db: Session = Depends(get_db)):
    return svc.item_out(_item(db, item_id))


class DecisionBody(BaseModel):
    decision: Literal["approve", "correct", "reject"]
    corrected_check: str | None = None
    corrected_details: dict | None = None   # age: {op, value}; drug types: {drugs, months, min_count, intolerance_counts, established}
    note: str = ""


@router.post("/review-items/{item_id}/decision")
def decide(item_id: str, body: DecisionBody, user: User = Depends(require("kb_reviewer")), db: Session = Depends(get_db)):
    it = _item(db, item_id)
    note = body.note.strip()
    if body.decision != "approve" and not note:
        raise ApiError(400, "NOTE_REQUIRED", "Add a short note saying why.")
    if body.decision == "correct" and body.corrected_check not in CHECKS:
        raise ApiError(400, "CHECK_REQUIRED", "Pick the corrected check type.")
    rec = _record(db, it.record_id)
    if rec.approved_into:
        raise ApiError(409, "ALREADY_APPROVED", f"This version was already approved as {rec.approved_into}; its decisions are final.")
    params = None
    if body.decision == "correct":
        if it.criterion_key not in corr.leaf_keys(rec):
            raise ApiError(400, "BAD_CORRECTION", "This flag isn't about one requirement, so it can't be corrected. "
                                                  "Approve it, or reject it and upload the policy again.")
        params = corr.check_details(body.corrected_check, body.corrected_details)
    # deciding again replaces the earlier decision (api.md)
    it.status, it.decision, it.note = "decided", body.decision, note
    it.corrected_check = body.corrected_check if body.decision == "correct" else None
    it.corrected_params = params
    it.reviewer, it.decided_at = user.username, now()
    audit.write(db, user, f"review_item.{body.decision}", item_id)
    db.commit()
    return svc.item_out(it)