"""Patients (api.md). Clinic staff only: KB reviewers and admins get 403 (SDS 4.5).

GET  /patients              ?disease=ra|asthma|ad&q=text      {"items": [PatientSummary]}
GET  /patients/{id}                                           PatientSummary
POST /patients/import       multipart: file (one FHIR .json)  201 ImportResult; 400 if the file can't be used
"""
from typing import Literal

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..errors import ApiError
from ..models import Evaluation, Patient, User
from ..security import require
from ..services import patients as svc
from ..timeutil import iso

router = APIRouter()
STAFF = require("clinic_staff")
MAX_UPLOAD_MB = 25


def eval_summary(e: Evaluation | None) -> dict | None:
    if e is None:
        return None
    return {"evaluation_id": e.evaluation_id, "created_at": iso(e.created_at), "root_result": e.root_result,
            "root_result_if_attested": e.root_result_if_attested, "decision": e.decision}


def latest_evaluations(db: Session, patient_ids: list[str] | None = None) -> dict[str, Evaluation]:
    q = select(Evaluation).order_by(Evaluation.created_at)
    if patient_ids is not None:
        q = q.where(Evaluation.patient_id.in_(patient_ids))
    return {e.patient_id: e for e in db.scalars(q)}        # later rows overwrite earlier ones -> newest wins


def patient_out(p: Patient, last: Evaluation | None) -> dict:
    return {**p.summary_json, "last_evaluation": eval_summary(last)}


@router.get("/patients")
def list_patients(disease: Literal["ra", "asthma", "ad"] | None = None, q: str | None = None,
                  _: User = Depends(STAFF), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(Patient)))
    if disease:
        rows = [p for p in rows if p.summary_json.get("disease") == disease]
    if q and q.strip():
        words = q.lower().split()
        def text(p):
            s = p.summary_json
            return " ".join(str(s.get(k) or "") for k in ("patient_id", "display_name", "requested_drug", "payer",
                                                          "record_id", "icd10")).lower()
        rows = [p for p in rows if all(w in text(p) for w in words)]
    rows.sort(key=lambda p: (p.summary_json.get("display_name") or "").lower())
    last = latest_evaluations(db)
    return {"items": [patient_out(p, last.get(p.patient_id)) for p in rows]}


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str, _: User = Depends(STAFF), db: Session = Depends(get_db)):
    p = db.get(Patient, patient_id)
    if not p:
        raise ApiError(404, "NOT_FOUND", "No patient with that id.")
    return patient_out(p, latest_evaluations(db, [patient_id]).get(patient_id))


@router.post("/patients/import", status_code=201)
async def import_patient(file: UploadFile = File(...), user: User = Depends(STAFF), db: Session = Depends(get_db)):
    data = await file.read()
    if not data:
        raise ApiError(400, "BAD_FILE", "The file is empty.")
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise ApiError(400, "BAD_FILE", f"The file is larger than {MAX_UPLOAD_MB} MB.")
    try:
        summary, notes = svc.import_upload(db, data, file.filename or "upload.json")
    except svc.ChartError as e:
        raise ApiError(400, "BAD_FILE", str(e)) from e
    audit.write(db, user, "patient.import", summary["patient_id"])
    db.commit()
    p = db.get(Patient, summary["patient_id"])
    return {"patient": patient_out(p, latest_evaluations(db, [p.patient_id]).get(p.patient_id)), "notes": notes}
