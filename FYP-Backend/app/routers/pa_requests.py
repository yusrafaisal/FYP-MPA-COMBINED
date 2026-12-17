"""PA requests (not in the original api.md; added Dec 2026).

An admin (Zara) makes a request for ONE patient, ONE drug and ONE payer. Clinic staff (Ayesha) check the chart for it.
Whether a rule record exists is worked out on every read, so nothing has to be updated when a KB reviewer approves one.
A request counts as "having a rule record" only when an ACTIVE rule record that is IN USE and was NOT generated from the
normalized folder (source upload or review) exists for the drug + payer.

GET  /pa-requests/options           admin         {"drugs": [...], "payers": [...]}
GET  /pa-requests/patients          admin         {"items": [patient + their open requests]}   (no chart results)
POST /pa-requests                   admin         {"patient_id", "drug", "payer"}   201 PaRequest   409 DUPLICATE_REQUEST
GET  /pa-requests                   clinic_staff  {"items": [PaRequest]}  newest first
POST /pa-requests/{id}/check        clinic_staff  201 Evaluation (C4)   409 NO_RECORD when no active rule record exists
GET  /pa-requests/needed            kb_reviewer   {"items": [{drug, payer, count, since}]}  policies nobody has uploaded yet

Nothing here changes matching, sorting or extraction: the check calls the existing evaluations.create.
"""
import re
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..errors import ApiError
from ..models import Evaluation, PaRequest, Patient, RuleRecord, User
from ..security import require
from ..services import matcher as m
from ..services import records as rsvc
from ..services.extraction import PAYER_NAMES, payer_parts, UploadRefused
from ..timeutil import as_utc, iso, now
from . import evaluations as ev
from .patients import eval_summary

router = APIRouter()
ADMIN = require("admin")
STAFF = require("clinic_staff")
KB = require("kb_reviewer")


# ------------------------------------------------------------------ matching a request to a rule record
def _key(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _ingredient(drug: str) -> str | None:
    """The ingredient a typed drug name stands for (brand or generic), from Sakina's vocab; None if unknown."""
    k = _key(drug)
    for ing, d in m.vocab().drugs.items():
        if k == _key(ing) or k in {_key(n) for n in d.get("names", [])}:
            return ing
    return None


def _payer_part(payer: str) -> list[str]:
    try:
        _, part, plan = payer_parts(payer)
    except UploadRefused as e:
        raise ApiError(400, "BAD_PAYER", e.message) from e
    return [part, plan]


def _live_records(db: Session) -> list[RuleRecord]:
    """Records patients can really be checked against: approved (active), in use, and uploaded or corrected in the app."""
    return list(db.scalars(select(RuleRecord).where(RuleRecord.status == "active", RuleRecord.in_use,
                                                    RuleRecord.source != "repo")))


def find_record(records: list[RuleRecord], drug: str, payer: str) -> RuleRecord | None:
    want = _payer_part(payer)
    ing, k = _ingredient(drug), _key(drug)
    best = None
    for r in records:
        if (r.base_id or r.record_id).split("__")[1:3] != want:
            continue
        if _key(r.drug) == k:
            return r                                   # same drug name: the best match
        if ing and r.requested_ingredient == ing:
            best = best or r                           # same ingredient (e.g. Xolair vs "Omalizumab Products")
    return best


# ------------------------------------------------------------------ the shapes
def _request_out(r: PaRequest, p: Patient | None, records: list[RuleRecord], evals: list[Evaluation]) -> dict:
    rec = find_record(records, r.drug, r.payer)
    last = None
    if rec:
        base = rsvc.base_of(rec.record_id)
        mine = [e for e in evals if e.patient_id == r.patient_id and rsvc.base_of(e.record_id) == base
                and as_utc(e.created_at) >= as_utc(r.created_at)]
        last = max(mine, key=lambda e: e.created_at, default=None)
    s = (p.summary_json if p else {}) or {}
    return {
        "request_id": r.request_id,
        "patient": {"patient_id": r.patient_id, "display_name": s.get("display_name") or r.patient_id, "age": s.get("age"),
                    "sex": s.get("sex"), "disease": s.get("disease"), "icd10": s.get("icd10")},
        "drug": r.drug, "payer": r.payer, "created_at": iso(r.created_at), "created_by": r.created_by,
        "record_id": rec.record_id if rec else None,
        "state": "checked" if last else ("waiting" if rec else "no_record"),
        "last_evaluation": eval_summary(last),
    }


def _all(db: Session) -> list[dict]:
    reqs = list(db.scalars(select(PaRequest).order_by(PaRequest.created_at.desc())))
    patients = {p.patient_id: p for p in db.scalars(select(Patient))}
    records = _live_records(db)
    evals = list(db.scalars(select(Evaluation)))
    return [_request_out(r, patients.get(r.patient_id), records, evals) for r in reqs]


# ------------------------------------------------------------------ routes
@router.get("/pa-requests/options")
def options(_: User = Depends(ADMIN), db: Session = Depends(get_db)):
    drugs = sorted({d for d in db.scalars(select(RuleRecord.drug)) if d}, key=str.lower)
    return {"drugs": drugs, "payers": PAYER_NAMES}


@router.get("/pa-requests/patients")
def patients_for_requests(_: User = Depends(ADMIN), db: Session = Depends(get_db)):
    open_by: dict[str, list[dict]] = {}
    for r in _all(db):
        if r["state"] != "checked":
            open_by.setdefault(r["patient"]["patient_id"], []).append(
                {"request_id": r["request_id"], "drug": r["drug"], "payer": r["payer"], "state": r["state"]})
    rows = sorted(db.scalars(select(Patient)), key=lambda p: (p.summary_json.get("display_name") or "").lower())
    keep = ("patient_id", "display_name", "sex", "birth_date", "age", "disease", "icd10", "requested_drug", "payer",
            "plan_type", "request_date")
    return {"items": [{**{k: p.summary_json.get(k) for k in keep}, "requests": open_by.get(p.patient_id, [])} for p in rows]}


class NewRequest(BaseModel):
    patient_id: str
    drug: str
    payer: str


@router.post("/pa-requests", status_code=201)
def create(body: NewRequest, user: User = Depends(ADMIN), db: Session = Depends(get_db)):
    p = db.get(Patient, body.patient_id)
    if not p:
        raise ApiError(404, "NOT_FOUND", "No patient with that id.")
    drug, payer = body.drug.strip(), body.payer.strip()
    if not drug:
        raise ApiError(400, "BAD_DRUG", "Type the drug name.")
    _payer_part(payer)                                         # 400 BAD_PAYER if it is not one of the five
    canonical = next(n for n in PAYER_NAMES if n.lower() == payer.lower())
    for r in _all(db):                                         # one open request per patient + drug + payer
        if (r["patient"]["patient_id"] == p.patient_id and r["payer"] == canonical and _key(r["drug"]) == _key(drug)
                and r["state"] != "checked"):
            raise ApiError(409, "DUPLICATE_REQUEST", f"This patient already has an open request for {r['drug']} with {canonical}.")
    row = PaRequest(request_id=f"req-{uuid.uuid4().hex[:10]}", patient_id=p.patient_id, drug=drug, payer=canonical,
                    created_by=user.username, created_at=now())
    db.add(row)
    audit.write(db, user, "pa_request.create", f"{p.patient_id} {drug} {canonical}")
    db.commit()
    return _request_out(row, p, _live_records(db), [])


@router.get("/pa-requests")
def list_requests(_: User = Depends(STAFF), db: Session = Depends(get_db)):
    return {"items": _all(db)}


@router.post("/pa-requests/{request_id}/check", status_code=201)
def check(request_id: str, user: User = Depends(STAFF), db: Session = Depends(get_db)):
    r = db.get(PaRequest, request_id)
    if not r:
        raise ApiError(404, "NOT_FOUND", "No request with that id.")
    rec = find_record(_live_records(db), r.drug, r.payer)
    if not rec:
        raise ApiError(409, "NO_RECORD", f"No rule record exists yet for {r.drug} with {r.payer}. "
                                         "The KB reviewer has been asked for one; you can check once it is approved.")
    # the existing check, unchanged: Sakina's matcher against exactly this record
    return ev.create(ev.EvaluateBody(patient_id=r.patient_id, record_id=rec.record_id), user, db)


@router.get("/pa-requests/needed")
def needed(_: User = Depends(KB), db: Session = Depends(get_db)):
    groups: dict[tuple[str, str], dict] = {}
    for r in reversed(_all(db)):                              # oldest first, so "since" is the first request
        if r["state"] != "no_record":
            continue
        g = groups.setdefault((r["payer"], _key(r["drug"])), {"drug": r["drug"], "payer": r["payer"], "count": 0,
                                                              "since": r["created_at"]})
        g["count"] += 1
    return {"items": sorted(groups.values(), key=lambda g: g["since"])}
