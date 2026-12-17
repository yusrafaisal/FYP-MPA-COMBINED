"""Patients: read Synthea chart files with Sakina's chart reader, and turn them into PatientSummary rows (api.md).

How each chart is read (the same functions Sakina's matcher and answer keys use, so the picks agree with the keys):
  chart           matcher.chart_reader_synthea.read_chart
  requested drug  engine.find_request: earliest ACTIVE order for a drug that has a rule record (else earliest order)
  insurer         engine.payer_on: the insurance on the request date (claim coverage)
  rule record     engine.pick_record: same drug + same payer part of the record id; none -> record_id null
  disease         first problem-list code that is RA (M05, M06), asthma (J45) or atopic dermatitis (L20)

Charts with no order for a drug we hold a policy for are background patients (Synthea makes the whole town):
the folder loader skips them. A file uploaded through the UI is always imported, with a note saying what was missing.
"""
import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..models import ChartFile, Patient, RuleRecord
from ..timeutil import as_utc, now
from . import matcher as m

log = logging.getLogger("pa.patients")
INFO_FILES = ("practitionerInformation", "hospitalInformation")    # Synthea side files, not patients
PLAN_WORDS = [("medi-cal", "medicaid"), ("medicaid", "medicaid"), ("medicare", "medicare"), ("commercial", "commercial")]
EXTRA_DISEASES = {"ad": {"icd10_prefixes": ["L20"], "snomed": []}}   # not in vocab.json yet (no eczema patients)


class ChartError(ValueError):
    """The file can't be used; the message says why in plain words."""


# ------------------------------------------------------------------ practitioners (prescriber specialty)
@lru_cache(maxsize=1)
def practitioners() -> dict:
    """Every practitionerInformation*.json under PATIENTS_DIR, merged: prescriber reference -> specialty codes."""
    files = [str(p) for p in config.PATIENTS_DIR.rglob("*practitionerInformation*.json")]
    out = m.load_practitioners(files) if files else {}
    log.info("practitioners: %d from %d file(s)", len(out), len(files))
    return out


def _referenced(chart: dict, pracs: dict) -> dict:
    """Keep only the prescribers this chart points to, so each stored chart stays small."""
    refs = {x.get("requester") for x in chart["medications"]} | {e.get("practitioner") for e in chart["encounters"]}
    return {r: pracs[r] for r in refs if r and r in pracs}


# ------------------------------------------------------------------ small helpers
def _title(s: str) -> str:
    return re.sub(r"\b\w", lambda c: c.group().upper(), s)


def _clean_name(s: str) -> str:
    """Synthea adds digits to names ("Ahmed109 Balistreri607"); drop them for display, as Maria's UI does."""
    return re.sub(r"\s+", " ", re.sub(r"\d+", "", s)).strip()


def _age_on(birth: str | None, day: str | None) -> int | None:
    if not birth or not day:
        return None
    by, bm, bd = map(int, birth.split("-"))
    y, mo, d = map(int, day.split("-"))
    return y - by - ((mo, d) < (bm, bd))


def _disease(chart: dict, allowed: set[str] | None) -> tuple[str | None, str | None]:
    """(disease, icd10) from the first matching problem-list code. allowed = the matched record's diseases."""
    defs = {**m.vocab().v["diseases"], **EXTRA_DISEASES}
    snomed_hit = None
    for c in chart["conditions"]:
        for code in (x.get("code") or "" for x in c["codes"]):
            for dz, d in defs.items():
                if allowed and dz not in allowed:
                    continue
                if any(code.startswith(p) for p in d.get("icd10_prefixes", [])):
                    return dz, code
                if code in d.get("snomed", []) and not snomed_hit:
                    snomed_hit = (dz, None)
    return snomed_hit or (None, None)


def _brand(ingredient: str) -> str:
    names = m.vocab().drugs.get(ingredient, {}).get("names", [])
    return _title(next((n for n in names if n != ingredient), ingredient))


# ------------------------------------------------------------------ one chart -> summary
def summarize(chart: dict, records: dict[str, RuleRecord]) -> tuple[dict | None, list[str]]:
    """Returns (PatientSummary without last_evaluation, notes). Summary is None if there's no diagnosis we cover."""
    notes = []
    ingredients = sorted({r.requested_ingredient for r in records.values() if r.requested_ingredient})
    req, ing = m.find_request(chart, m.vocab(), ingredients)
    payer = rid = None
    if req:
        notes.append(f"Requested drug: {req['display']}, ordered {req['date']} (order status: {req['status']}).")
        payer = m.payer_on(chart, req["date"])
        notes.append(f"Insurer on the request date: {payer}." if payer else "No insurance found on the request date.")
        slim = {k: {"requested_ingredient": r.requested_ingredient} for k, r in records.items()}
        tok = m.vocab().payer_token(payer)
        rid = m.pick_record(slim, ing, tok, req, m.vocab())     # skips a record that doesn't cover this product form
        if rid:
            notes.append(f"Matched policy: {rid}.")
        else:
            plain = m.pick_record(slim, ing, tok)                # same drug + payer, but the form isn't covered?
            why = f" ({m.not_covered_reason(plain, req, m.vocab())})" if plain else ""
            notes.append(f"No policy on file for {_brand(ing)} + {payer or 'unknown insurer'}{why}.")
    else:
        notes.append("No order for a drug we hold a payer policy for, so there is nothing to check yet.")

    rec = records.get(rid) if rid else None
    allowed = {i.get("disease") for i in rec.sorted_json.get("indications", []) if i.get("disease")} if rec else None
    disease, icd10 = _disease(chart, allowed)
    if not disease and allowed:                      # record's disease not on the chart: say so, still show the patient
        disease, icd10 = _disease(chart, None)
        if disease:
            notes.append(f"The chart's diagnosis ({disease}) is not one this policy covers.")
    if not disease:
        return None, notes + ["No rheumatoid arthritis, asthma or atopic dermatitis diagnosis on the problem list."]

    p = chart["patient"]
    request_date = req["date"] if req else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    low = (payer or "").lower()
    plan = next((pl for w, pl in PLAN_WORDS if w in low), None)
    summary = {
        "patient_id": p.get("id"),
        "display_name": _clean_name(p.get("name") or "") or p.get("id"),
        "sex": p.get("sex") or "unknown",
        "birth_date": p.get("birth_date") or "",
        "age": _age_on(p.get("birth_date"), request_date),
        "disease": disease,
        "icd10": icd10 or "—",
        "requested_drug": rec.drug if rec else (_brand(ing) if ing else "No drug"),
        "payer": re.sub(r"\b(commercial|medicare|medicaid|medi-cal)\b", "", payer or "Unknown", flags=re.I).strip(),
        "plan_type": rec.plan_type if rec else (_title(plan) if plan else "—"),
        "record_id": rid,
        "request_date": request_date,
    }
    return summary, notes


def read_file(path: Path, records: dict[str, RuleRecord]) -> tuple[dict | None, dict | None, list[str]]:
    """(summary, chart, notes) for one chart file. Raises ChartError if the file is not a usable FHIR bundle."""
    try:
        with open(path, encoding="utf-8") as f:
            bundle = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ChartError(f"This file can't be read as JSON ({type(e).__name__}).") from e
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle" or not isinstance(bundle.get("entry"), list):
        raise ChartError('This file isn\'t a FHIR bundle (it needs resourceType "Bundle" and a list of entries).')
    if not any((e.get("resource") or {}).get("resourceType") == "Patient" for e in bundle["entry"]):
        raise ChartError("No Patient in this file.")
    try:
        chart = m.read_chart(str(path), practitioners())
    except Exception as e:  # a strange bundle must give a clear message, not a crash
        raise ChartError(f"The chart reader could not read this file ({type(e).__name__}: {e}).") from e
    chart["practitioners"] = _referenced(chart, chart.get("practitioners") or {})
    summary, notes = summarize(chart, records)
    return summary, chart, notes


def _save(db: Session, summary: dict, chart: dict, source: str) -> None:
    p = db.get(Patient, summary["patient_id"])
    if p is None:
        db.add(Patient(patient_id=summary["patient_id"], summary_json=summary, record_id=summary["record_id"],
                       source_file=source, chart_json=chart, imported_at=now()))
    else:                                         # re-import: replace the chart, keep its evaluations
        p.summary_json, p.record_id, p.source_file, p.chart_json, p.imported_at = (
            summary, summary["record_id"], source, chart, now())


def _records(db: Session) -> dict[str, RuleRecord]:
    """The rule records patients can be matched to: only the version in use for each drug + payer + plan.
    An uploaded version is in use only after a KB reviewer approves it."""
    return {r.record_id: r for r in db.scalars(select(RuleRecord).where(RuleRecord.in_use))}


# ------------------------------------------------------------------ folder loader (runs on every start)
def load_folder(db: Session) -> dict:
    """Read every chart under PATIENTS_DIR. Files already loaded and not changed since are skipped,
    so only the first start is slow (a few minutes for ~600 charts)."""
    stats = {"added": 0, "updated": 0, "unchanged": 0, "no_drug": 0, "no_diagnosis": 0, "unreadable": 0}
    if not config.PATIENTS_DIR.is_dir():
        log.warning("patients folder not found: %s", config.PATIENTS_DIR)
        return stats
    files = sorted(p for p in config.PATIENTS_DIR.rglob("*.json") if not any(w in p.name for w in INFO_FILES))
    checked = {c.source: c for c in db.scalars(select(ChartFile))}
    records = _records(db)
    log.info("patients: checking %d chart files in %s (the first start reads them all and takes a while)",
             len(files), config.PATIENTS_DIR)
    for i, path in enumerate(files, 1):
        source = path.relative_to(config.PATIENTS_DIR).as_posix()
        mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        seen = checked.get(source)
        if seen and mtime <= as_utc(seen.checked_at):
            stats["unchanged"] += 1
            continue
        patient_id = None
        try:
            summary, chart, _ = read_file(path, records)
            if summary is None:
                outcome = "no_diagnosis"
            elif summary["requested_drug"] == "No drug":
                outcome = "no_drug"                 # background patient: nothing to request
            else:
                outcome, patient_id = "patient", summary["patient_id"]
                stats["added" if not seen or seen.outcome != "patient" else "updated"] += 1
                _save(db, summary, chart, source)
        except ChartError as e:
            outcome = "unreadable"
            log.warning("patients: skipped %s: %s", source, e)
        if outcome != "patient":
            stats[outcome] += 1
        if seen:
            seen.checked_at, seen.outcome, seen.patient_id = now(), outcome, patient_id
        else:
            db.add(ChartFile(source=source, checked_at=now(), outcome=outcome, patient_id=patient_id))
        if i % 50 == 0:
            db.commit()
            log.info("patients: %d / %d files read", i, len(files))
    db.commit()
    stats["re_picked"] = repick_all(db, records)
    with_policy = db.query(Patient).filter(Patient.record_id.is_not(None)).count()
    log.info("patients: %s -> in database: %d (%d with a policy, %d without)",
             stats, db.query(Patient).count(), with_policy, db.query(Patient).count() - with_policy)
    return stats


def repick_all(db: Session, records: dict[str, RuleRecord]) -> int:
    """Work out drug, insurer and rule record again for every stored patient, from the stored chart (no file reading).
    So after a `git pull` (new matcher rules, vocab or records) patients pick up the change on the next start,
    even though their chart files did not change. Returns how many patients changed."""
    changed = 0
    for p in db.scalars(select(Patient)):
        summary, _ = summarize(p.chart_json, records)
        if summary and summary != p.summary_json:
            p.summary_json, p.record_id = summary, summary["record_id"]
            changed += 1
    db.commit()
    if changed:
        log.info("patients: %d patient(s) changed after re-checking with the current matcher and records", changed)
    return changed


# ------------------------------------------------------------------ one uploaded file (POST /patients/import)
def import_upload(db: Session, data: bytes, filename: str) -> tuple[dict, list[str]]:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        tmp.write(data)
    try:
        summary, chart, notes = read_file(Path(tmp.name), _records(db))
    finally:
        os.unlink(tmp.name)
    if summary is None:
        raise ChartError(notes[-1])
    chart["source_file"] = filename
    keep = config.UPLOADS_DIR / "patients"           # a copy of what was uploaded, for the record
    keep.mkdir(parents=True, exist_ok=True)
    (keep / f"{summary['patient_id']}.json").write_bytes(data)
    _save(db, summary, chart, f"upload:{filename}")
    return summary, notes
