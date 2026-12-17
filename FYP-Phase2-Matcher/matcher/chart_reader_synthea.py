"""Chart reader for Synthea FHIR bundles -> the chart shape in contracts/chart_format.md.

This is the ONLY file that knows about FHIR. To use Hamayel's converter later, write a second
reader that returns the same dict shape and pass it to the matcher instead.
"""
import glob
import json
import os


def _d(s):
    return (s or "")[:10] or None


def _ref(r, path):
    return {"resource_type": r["resourceType"], "resource_id": r.get("id"), "path": path}


def _codes(cc):
    return [{"system": c.get("system", ""), "code": c.get("code"), "display": c.get("display", "")}
            for c in (cc or {}).get("coding", [])]


def _course_days(r):
    """How many days a medication order is meant to last, or None if the order does not say.
    Looks at dispenseRequest.expectedSupplyDuration, then dosageInstruction.timing.repeat.boundsDuration / boundsPeriod."""
    mult = {"d": 1, "wk": 7, "mo": 30, "a": 365, "h": 1 / 24}
    sd = (r.get("dispenseRequest") or {}).get("expectedSupplyDuration")
    if sd and sd.get("value") is not None:
        return sd["value"] * mult.get(sd.get("code") or sd.get("unit"), 1)
    vp = (r.get("dispenseRequest") or {}).get("validityPeriod") or {}
    if vp.get("start") and vp.get("end"):          # Synthea writes the course as start and end dates
        from datetime import date as _vd
        return (_vd.fromisoformat(vp["end"][:10]) - _vd.fromisoformat(vp["start"][:10])).days
    rep = ((r.get("dosageInstruction") or [{}])[0].get("timing") or {}).get("repeat") or {}
    bd = rep.get("boundsDuration")
    if bd and bd.get("value") is not None:
        return bd["value"] * mult.get(bd.get("code") or bd.get("unit"), 1)
    bp = rep.get("boundsPeriod") or {}
    if bp.get("start") and bp.get("end"):
        from datetime import date as _dt
        return (_dt.fromisoformat(bp["end"][:10]) - _dt.fromisoformat(bp["start"][:10])).days + 1
    return None


def _period_days(rep):
    if not rep or not rep.get("period"):
        return None
    mult = {"d": 1, "wk": 7, "mo": 30, "a": 365, "h": 1 / 24}.get(rep.get("periodUnit"), None)
    if mult is None:
        return None
    freq = rep.get("frequency") or 1
    return rep["period"] * mult / freq


def load_practitioners(folder_or_files):
    """Build requester reference -> NUCC specialty codes from practitionerInformation*.json files."""
    files = []
    for x in ([folder_or_files] if isinstance(folder_or_files, str) else folder_or_files or []):
        files += glob.glob(os.path.join(x, "*practitionerInformation*.json")) if os.path.isdir(x) else [x]
    out = {}
    for f in files:
        for e in json.load(open(f, encoding="utf-8")).get("entry", []):
            r = e["resource"]
            if r["resourceType"] != "PractitionerRole":
                continue
            codes = sorted({c["code"] for s in r.get("specialty", []) for c in s.get("coding", [])})
            prac = r.get("practitioner", {})
            if prac.get("reference"):
                out[prac["reference"]] = codes
            ident = prac.get("identifier") or {}
            if ident:
                out[f"Practitioner?identifier={ident.get('system')}|{ident.get('value')}"] = codes
    return out


def read_chart(path, practitioners=None):
    bundle = json.load(open(path, encoding="utf-8"))
    R = [e["resource"] for e in bundle.get("entry", [])]
    meds = {"urn:uuid:" + r["id"]: r for r in R if r["resourceType"] == "Medication"}

    def med_code(r):
        cc = r.get("medicationCodeableConcept")
        if not cc and r.get("medicationReference"):
            cc = meds.get(r["medicationReference"]["reference"], {}).get("code")
        c = (cc or {}).get("coding", [{}])[0]
        return c.get("code"), c.get("display") or (cc or {}).get("text", "")

    chart = {"patient": {}, "conditions": [], "medications": [], "observations": [], "procedures": [],
             "encounters": [], "coverage": [], "allergies": [], "practitioners": practitioners or {},
             "source_file": os.path.basename(path)}
    for r in R:
        t = r["resourceType"]
        if t == "Patient":
            nm = (r.get("name") or [{}])[0]
            chart["patient"] = {"id": r["id"], "birth_date": _d(r.get("birthDate")), "sex": r.get("gender"),
                                "name": " ".join((nm.get("given") or []) + [nm.get("family", "")]).strip()}
        elif t == "Condition":
            chart["conditions"].append({
                "codes": _codes(r.get("code")), "onset": _d(r.get("onsetDateTime")),
                "abatement": _d(r.get("abatementDateTime")),
                "status": ((r.get("clinicalStatus") or {}).get("coding") or [{}])[0].get("code"),
                "ref": _ref(r, "code")})
        elif t in ("MedicationRequest", "MedicationAdministration"):
            code, disp = med_code(r)
            if t == "MedicationRequest":
                di = (r.get("dosageInstruction") or [{}])[0]
                dq = ((di.get("doseAndRate") or [{}])[0]).get("doseQuantity") or {}
                rep = (di.get("timing") or {}).get("repeat")
                date, status = _d(r.get("authoredOn")), r.get("status")
                stop = ((r.get("statusReason") or {}).get("text"))
                requester = (r.get("requester") or {}).get("reference")
                # Synthea writes one extra MedicationRequest (pointing to a Medication resource) per clinic dose
                is_dose = "medicationReference" in r
            else:
                dq = (r.get("dosage") or {}).get("dose") or {}
                rep, stop, requester, is_dose = None, None, None, True
                date = _d(r.get("effectiveDateTime") or (r.get("effectivePeriod") or {}).get("start"))
                status = r.get("status")
            chart["medications"].append({
                "kind": "request" if t == "MedicationRequest" else "administration",
                "rxnorm": code, "display": disp, "date": date, "status": status, "stop_reason": stop,
                "dose_value": dq.get("value"), "dose_unit": dq.get("unit"), "period_days": _period_days(rep),
                "requester": requester, "is_dose_record": is_dose, "ref": _ref(r, "medication"),
                "course_days": _course_days(r) if t == "MedicationRequest" else None})
        elif t == "Observation":
            c = (r.get("code", {}).get("coding") or [{}])[0]
            vq = r.get("valueQuantity")
            if vq is None:
                continue
            chart["observations"].append({
                "loinc": c.get("code"), "display": c.get("display", ""), "value": vq.get("value"),
                "unit": vq.get("unit"), "date": _d(r.get("effectiveDateTime")), "ref": _ref(r, "valueQuantity")})
        elif t == "Procedure":
            c = (r.get("code", {}).get("coding") or [{}])[0]
            chart["procedures"].append({
                "snomed": c.get("code"), "display": c.get("display", ""),
                "date": _d(r.get("performedDateTime") or (r.get("performedPeriod") or {}).get("start")),
                "ref": _ref(r, "code")})
        elif t == "Encounter":
            chart["encounters"].append({
                "class": (r.get("class") or {}).get("code"),
                "type_codes": [c.get("code") for ty in r.get("type", []) for c in ty.get("coding", [])],
                "date": _d((r.get("period") or {}).get("start")),
                "practitioner": ((r.get("participant") or [{}])[0].get("individual") or {}).get("reference"),
                "ref": _ref(r, "class")})
        elif t == "ExplanationOfBenefit":
            for c in r.get("contained", []):
                if c["resourceType"] == "Coverage" and (c.get("type") or {}).get("text"):
                    chart["coverage"].append({"payer": c["type"]["text"],
                                              "date": _d((r.get("billablePeriod") or {}).get("start")),
                                              "ref": _ref(r, "contained.Coverage.type")})
        elif t == "AllergyIntolerance":
            chart["allergies"].append({"codes": _codes(r.get("code")), "date": _d(r.get("recordedDate")),
                                       "ref": _ref(r, "code")})
    for k in ("medications", "observations", "procedures", "encounters", "coverage", "conditions"):
        chart[k].sort(key=lambda x: x.get("date") or x.get("onset") or "")
    return chart
