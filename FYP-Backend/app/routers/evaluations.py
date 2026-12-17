"""Evaluations (api.md, C4). Clinic staff only. Plain code, no AI: Sakina's matcher.engine.evaluate.

POST /evaluations                {"patient_id", "record_id"?, "therapy_phase"?}   201 Evaluation (C4, unchanged)
GET  /evaluations?patient_id=    newest first                                   {"items": [EvaluationSummary]}
GET  /evaluations/{id}                                                          Evaluation (C4)

An evaluation is never changed after it is saved; running again makes a new one (SDS FR-CM-08).
Draft rule records can be evaluated (all 21 are draft for now); the result says which status the record had.
"""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..errors import ApiError
from ..models import Evaluation, Patient, RuleRecord, User
from ..security import require
from ..services import matcher as m
from ..timeutil import now
from .patients import eval_summary

router = APIRouter()
STAFF = require("clinic_staff")


class EvaluateBody(BaseModel):
    patient_id: str
    record_id: str | None = None
    therapy_phase: Literal["initial", "continuation"] = "initial"


@router.post("/evaluations", status_code=201)
def create(body: EvaluateBody, user: User = Depends(STAFF), db: Session = Depends(get_db)):
    p = db.get(Patient, body.patient_id)
    if not p:
        raise ApiError(404, "NOT_FOUND", "No patient with that id.")
    record_id = body.record_id or p.record_id
    if not record_id:
        raise ApiError(409, "NO_POLICY", "This patient has no payer policy on file, so there is nothing to check against.")
    rec = db.get(RuleRecord, record_id)
    if not rec:
        raise ApiError(404, "NOT_FOUND", f"No rule record called {record_id}.")
    try:
        result = m.evaluate(rec.sorted_json, p.chart_json, m.vocab(), phase=body.therapy_phase)
    except ValueError as e:      # the matcher's own words: no order for the drug, or no criteria set for the diagnosis
        raise ApiError(409, "NOT_EVALUABLE", f"This patient can't be checked against {record_id}: {e}.") from e
    result["sorted_record_sha256"] = rec.sorted_sha256   # fingerprint of the exact record version used
    result["record_status"] = rec.status                   # draft or active at the time of the check
    result["record_version"] = rec.version or 1

    db.add(Evaluation(
        evaluation_id=result["evaluation_id"], patient_id=p.patient_id, record_id=record_id,
        therapy_phase=body.therapy_phase, created_by=user.username,
        created_at=now(),                                 # exact time, so "newest first" never ties
        root_result=result["root_result"], root_result_if_attested=result["root_result_if_attested"],
        decision=result["decision"], result_json=result))
    audit.write(db, user, "evaluation.create", f"{p.patient_id} {record_id} {body.therapy_phase} -> {result['decision']}")
    db.commit()
    return result


@router.get("/evaluations")
def list_evaluations(patient_id: str | None = None, _: User = Depends(STAFF), db: Session = Depends(get_db)):
    q = select(Evaluation).order_by(Evaluation.created_at.desc(), Evaluation.evaluation_id)
    if patient_id:
        q = q.where(Evaluation.patient_id == patient_id)
    return {"items": [eval_summary(e) for e in db.scalars(q)]}


@router.get("/evaluations/{evaluation_id}")
def get_evaluation(evaluation_id: str, _: User = Depends(STAFF), db: Session = Depends(get_db)):
    e = db.get(Evaluation, evaluation_id)
    if not e:
        raise ApiError(404, "NOT_FOUND", "No evaluation with that id.")
    return e.result_json
