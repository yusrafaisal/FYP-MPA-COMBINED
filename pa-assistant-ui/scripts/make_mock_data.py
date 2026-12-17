"""Build the UI's sample data from Sakina's sorted rule records.

Usage (from the maria_ui folder):
    python scripts/make_mock_data.py --matcher ../sakina_matcher

Writes src/mock/*.json. The criteria text and tree shapes are real (copied
from the sorted records); the patients and their results are made up so the
screens show every one of the five SDS labels.
"""
import argparse
import copy
import glob
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "src", "mock")

# ---------------------------------------------------------------- helpers

def ev(rtype, rid, path, date, display, value=None, unit=None):
    return {"resource_type": rtype, "resource_id": rid, "path": path, "date": date,
            "display": display, "value": value, "unit": unit}


def leaf(result, code, text, evidence=None, needed=None):
    return {"result": result, "reason_code": code, "reason_text": text,
            "evidence": evidence or [], "what_is_needed": needed}


def rollup(node):
    """SDS 4.3 roll-up, copied from the SDS evaluate() function."""
    if node["node_type"] == "criterion":
        return node["result"]
    results = [rollup(c) for c in node["children"]]
    live = [r for r in results if r != "Not Applicable"]
    if not live:
        node["result"] = "Not Applicable"
        return node["result"]
    order = ("Not Met", "Missing", "Unclear") if node["operator"] == "ALL" else ("Met", "Missing", "Unclear")
    for r in order:
        if r in live:
            node["result"] = r
            return r
    node["result"] = "Met" if node["operator"] == "ALL" else "Not Met"
    return node["result"]


def leaves(node):
    if node["node_type"] == "criterion":
        yield node
    else:
        for c in node["children"]:
            yield from leaves(c)


def load_set(matcher, record_id, disease, phase="initial"):
    path = os.path.join(matcher, "normalized", record_id + ".json")
    rec = json.load(open(path, encoding="utf-8"))
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    for ind in rec["indications"]:
        for cs in ind["criteria_sets"]:
            if cs["in_scope"] and ind["disease"] == disease and cs["therapy_phase"] == phase:
                return rec, ind, cs, sha
    raise SystemExit(f"no in-scope {disease}/{phase} set in {record_id}")


def build_eval(matcher, n, patient, record_id, disease, answers, defaults):
    rec, ind, cs, sha = load_set(matcher, record_id, disease)
    tree = copy.deepcopy(cs["root"])
    for lf in leaves(tree):
        for k in ("original_type", "chart_fact_key", "params", "applies_when", "needs_review",
                  "review_reasons", "notes", "filled_by", "in_scope"):
            lf.pop(k, None)
        a = answers.get(lf["criterion_id"] + "|" + lf["text"][:20]) or answers.get(lf["criterion_id"]) \
            or defaults.get(lf["criterion_id"] + "|" + lf["text"][:20]) or defaults.get(lf["criterion_id"])
        if a is None:
            raise SystemExit(f"no answer for {lf['criterion_id']}")
        lf.update({k: v for k, v in a.items() if k != "what_is_needed"})
        lf["_needed"] = a["what_is_needed"]
    root = rollup(tree)
    # "if the doctor signs": attestation leaves count as Met
    t2 = copy.deepcopy(tree)
    for lf in leaves(t2):
        if lf["reason_code"] == "ATTESTATION_REQUIRED":
            lf["result"] = "Met"
    root_att = rollup(t2)
    counts, outstanding = {}, []
    for lf in leaves(tree):
        counts[lf["result"]] = counts.get(lf["result"], 0) + 1
        needed = lf.pop("_needed")
        if lf["result"] in ("Not Met", "Missing", "Unclear"):
            outstanding.append({"key": lf["key"], "text": lf["text"], "result": lf["result"],
                                "reason_code": lf["reason_code"],
                                "what_is_needed": needed or lf["reason_text"]})
    return {
        "format": "evaluation/v1",
        "evaluation_id": f"8f1c2b9e-0000-4000-8000-{n:012d}",
        "created_at": "2026-12-09T08:00:00Z",
        "matcher_version": "0.1.0",
        "patient_id": patient["patient_id"],
        "patient_file": patient["patient_id"] + ".json",
        "record_id": record_id,
        "record_status": rec["status"],
        "sorted_record_sha256": sha,
        "indication_id": ind["indication_id"],
        "tier": cs["tier"],
        "therapy_phase": cs["therapy_phase"],
        "as_of": patient["request_date"],
        "as_of_source": f"MedicationRequest.authoredOn of the {rec['drug']} request",
        "root_result": root,
        "root_result_if_attested": root_att,
        "decision": "pass" if root_att == "Met" else "fail",
        "counts": counts,
        "tree": tree,
        "outstanding": outstanding,
    }

# ---------------------------------------------------------------- Cimzia + UHC (RA)

CIMZIA_OK = {
    "ra.mn.init.diagnosis": leaf("Met", "VALUE_OK",
        "RA on the problem list and latest CDAI before the request is 28 (> 10)",
        [ev("Condition", "cond-ra-01", "code.coding[0]", "2016-02-10", "Rheumatoid arthritis (M06.9)"),
         ev("Observation", "obs-cdai-07", "valueQuantity", "2019-02-20", "CDAI", 28, "{score}")]),
    "ra.mn.init.step_dmard": leaf("Met", "VALUE_OK",
        "Methotrexate 20 mg/week for 412 days before the request",
        [ev("MedicationRequest", "mr-mtx-03", "dosageInstruction[0]", "2017-12-28",
            "methotrexate 2.5 MG Oral Tablet", 20, "mg/week")]),
    "ra.mn.init.step_prior_biologic": leaf("Not Met", "VALUE_FAILS",
        "No targeted immunomodulator found before the request", [],
        "A prior biologic or JAK inhibitor, as another way through the step-therapy rule"),
    "ra.mn.init.currently_on_drug": leaf("Not Met", "VALUE_FAILS",
        "No Cimzia dose or order dated before this request", [],
        "Proof the patient is already on Cimzia (mainly for renewals)"),
    "ra.mn.init.attestation": leaf("Missing", "ATTESTATION_REQUIRED",
        "Needs a signed statement from the prescriber; this is never in a chart", [],
        "Prescriber signs the self-injection attestation on the request form"),
    "ra.mn.init.dosing_per_fda": leaf("Met", "VALUE_OK",
        "400 mg at weeks 0, 2 and 4, then 200 mg every 2 weeks, as on the FDA label",
        [ev("MedicationRequest", "mr-cimzia-01", "dosageInstruction[0]", "2019-03-04",
            "certolizumab pegol 200 MG/ML Prefilled Syringe", 400, "mg")]),
    "ra.mn.init.combination_exclusion": leaf("Met", "ABSENT_CONFIRMED",
        "3 active medicines on the list and none is a targeted immunomodulator", []),
    "ra.mn.init.prescriber_specialty": leaf("Met", "VALUE_OK",
        "Ordered by a rheumatologist (NUCC 207RR0500X)",
        [ev("Practitioner", "prac-rheum-02", "qualification[0].code", "2019-03-04",
            "Rheumatology", None, None)]),
}

# ---------------------------------------------------------------- Xolair + Cigna (asthma)

XOLAIR_OK = {
    "asthma.med.ne.initial.age_requirement": leaf("Met", "VALUE_OK",
        "29 years old on the request date (needs 6 or older)",
        [ev("Patient", "pat-as-01", "birthDate", "1992-02-11", "Date of birth")]),
    "asthma.med.ne.initial.fev1": leaf("Met", "VALUE_OK",
        "FEV1 68% of predicted on 20 May 2021 (needs < 80%)",
        [ev("Observation", "obs-fev1-04", "valueQuantity", "2021-05-20", "FEV1 % predicted", 68, "%")]),
    "asthma.med.ne.initial.fev1_fvc": leaf("Met", "VALUE_OK",
        "FEV1/FVC 0.71 on 20 May 2021 (needs < 0.80)",
        [ev("Observation", "obs-fev1fvc-04", "valueQuantity", "2021-05-20", "FEV1/FVC", 0.71, "{ratio}")]),
    "asthma.med.ne.initial.fev1_improvement_bronchodilator": leaf("Missing", "NO_DATA",
        "No before-and-after bronchodilator spirometry in the chart", [],
        "Spirometry before and after a short-acting bronchodilator"),
    "asthma.med.ne.initial.fev1_improvement_between_visits": leaf("Missing", "NOT_IN_STRUCTURED_DATA",
        "Our charts don't record FEV1 change between visits", [], "Note from the prescriber"),
    "asthma.med.ne.initial.fev1_improvement_treatment": leaf("Missing", "NOT_IN_STRUCTURED_DATA",
        "Our charts don't record FEV1 change after treatment", [], "Note from the prescriber"),
    "asthma.med.ne.initial.exercise_challenge_testing": leaf("Missing", "NOT_IN_STRUCTURED_DATA",
        "Exercise challenge tests are not recorded in our charts", [], "Exercise challenge test report"),
    "asthma.med.ne.initial.bronchial_challenge_testing": leaf("Missing", "NOT_IN_STRUCTURED_DATA",
        "Bronchial challenge tests are not recorded in our charts", [], "Bronchial challenge test report"),
    "asthma.med.ne.initial.ige_level": leaf("Met", "VALUE_OK",
        "Total IgE 245 IU/mL on 3 Nov 2020 (needs 30 or more)",
        [ev("Observation", "obs-ige-02", "valueQuantity", "2020-11-03", "IgE total", 245, "[IU]/mL")]),
    "asthma.med.ne.initial.allergen_test|Positive skin test f": leaf("Missing", "NO_DATA",
        "No allergen skin test in the chart", [], "A positive allergen skin test"),
    "asthma.med.ne.initial.allergen_test|Positive in vitro te": leaf("Met", "VALUE_OK",
        "House dust mite specific IgE 3.2 kU/L, positive",
        [ev("Observation", "obs-sige-01", "valueQuantity", "2020-11-03",
            "Dermatophagoides pteronyssinus IgE", 3.2, "k[IU]/L")]),
    "asthma.med.ne.initial.corticosteroid_therapy": leaf("Met", "VALUE_OK",
        "Fluticasone/salmeterol 500/50 twice a day for 14 months before the request",
        [ev("MedicationRequest", "mr-ics-02", "dosageInstruction[0]", "2020-04-02",
            "fluticasone propionate 0.5 MG / salmeterol 0.05 MG Dry Powder Inhaler", 1000, "ug/d")]),
    "asthma.med.ne.initial.additional_medication": leaf("Met", "VALUE_OK",
        "Montelukast 10 mg daily alongside the inhaler",
        [ev("MedicationRequest", "mr-mont-01", "dosageInstruction[0]", "2020-06-15",
            "montelukast 10 MG Oral Tablet", 10, "mg/d")]),
    "asthma.med.ne.initial.asthma_exacerbations": leaf("Met", "VALUE_OK",
        "3 oral prednisone bursts in the 12 months before the request (needs 2)",
        [ev("MedicationRequest", "mr-pred-07", "authoredOn", "2020-09-10", "prednisone 20 MG Oral Tablet"),
         ev("MedicationRequest", "mr-pred-08", "authoredOn", "2021-01-22", "prednisone 20 MG Oral Tablet"),
         ev("MedicationRequest", "mr-pred-09", "authoredOn", "2021-04-30", "prednisone 20 MG Oral Tablet")]),
    "asthma.med.ne.initial.hospitalization_exacerbation": leaf("Not Met", "VALUE_FAILS",
        "Encounters recorded, none is an asthma ED visit or admission in 12 months", [],
        "An asthma ED visit or hospital stay in the last 12 months"),
    "asthma.med.ne.initial.worsening_on_steroid_taper": leaf("Missing", "NOT_IN_STRUCTURED_DATA",
        "Worsening on steroid taper is not recorded in our charts", [], "Note from the prescriber"),
    "asthma.med.ne.initial.dosing": leaf("Met", "VALUE_OK",
        "300 mg every 4 weeks for IgE 245 IU/mL and 82 kg, within the 375 mg limit",
        [ev("MedicationRequest", "mr-xolair-01", "dosageInstruction[0]", "2021-06-14",
            "omalizumab 150 MG/ML Prefilled Syringe", 300, "mg")]),
    "asthma.med.ne.initial.prescriber_specialty": leaf("Met", "VALUE_OK",
        "Ordered by a pulmonologist (NUCC 207RP1001X)",
        [ev("Practitioner", "prac-pulm-01", "qualification[0].code", "2021-06-14",
            "Pulmonary Disease", None, None)]),
}

# ---------------------------------------------------------------- patients

PATIENTS = [
    dict(patient_id="SYN-RA-0001", display_name="Layla Hartmann", sex="female", birth_date="1964-08-19",
         disease="ra", icd10="M06.9", requested_drug="Cimzia", payer="UnitedHealthcare",
         plan_type="Commercial", record_id="cimzia__uhc__commercial", request_date="2019-03-04",
         scenario="Ready once the doctor signs", evaluated=True,
         answers={}),
    dict(patient_id="SYN-RA-0002", display_name="Omar Whitfield", sex="male", birth_date="1957-01-30",
         disease="ra", icd10="M06.9", requested_drug="Cimzia", payer="UnitedHealthcare",
         plan_type="Commercial", record_id="cimzia__uhc__commercial", request_date="2020-07-15",
         scenario="Planted failure: DMARD trial too short", evaluated=False,
         answers={"ra.mn.init.step_dmard": leaf("Not Met", "VALUE_FAILS",
             "Methotrexate taken for 41 days; the policy needs at least 90",
             [ev("MedicationRequest", "mr-mtx-11", "dosageInstruction[0]", "2020-05-05",
                 "methotrexate 2.5 MG Oral Tablet", 15, "mg/week")],
             "A DMARD trial of at least 3 months, or a documented intolerance")}),
    dict(patient_id="SYN-RA-0003", display_name="Grace Okafor", sex="female", birth_date="1972-11-02",
         disease="ra", icd10="M05.79", requested_drug="Cimzia", payer="UnitedHealthcare",
         plan_type="Commercial", record_id="cimzia__uhc__commercial", request_date="2021-02-09",
         scenario="Dose recorded in a unit we can't read", evaluated=False,
         answers={"ra.mn.init.dosing_per_fda": leaf("Unclear", "UNIT_MISMATCH",
             "Dose recorded as \"1 syringe\", which can't be turned into mg",
             [ev("MedicationRequest", "mr-cimzia-21", "dosageInstruction[0]", "2021-02-09",
                 "certolizumab pegol 200 MG/ML Prefilled Syringe", 1, "{syringe}")],
             "Dose written in mg on the order")}),
    dict(patient_id="SYN-AS-0001", display_name="Noah Delgado", sex="male", birth_date="1992-02-11",
         disease="asthma", icd10="J45.50", requested_drug="Xolair", payer="Cigna",
         plan_type="Commercial", record_id="xolair__cigna__commercial", request_date="2021-06-14",
         scenario="Meets every requirement", evaluated=True,
         answers={}),
    dict(patient_id="SYN-AS-0002", display_name="Priya Nair", sex="female", birth_date="1986-05-23",
         disease="asthma", icd10="J45.50", requested_drug="Xolair", payer="Cigna",
         plan_type="Commercial", record_id="xolair__cigna__commercial", request_date="2022-01-18",
         scenario="Planted failure: IgE too low", evaluated=False,
         answers={
             "asthma.med.ne.initial.age_requirement": leaf("Met", "VALUE_OK",
                 "35 years old on the request date (needs 6 or older)",
                 [ev("Patient", "pat-as-02", "birthDate", "1986-05-23", "Date of birth")]),
             "asthma.med.ne.initial.ige_level": leaf("Not Met", "VALUE_FAILS",
                 "Total IgE 22 IU/mL on 9 Dec 2021 (needs 30 or more)",
                 [ev("Observation", "obs-ige-12", "valueQuantity", "2021-12-09", "IgE total", 22, "[IU]/mL")],
                 "IgE of 30 IU/mL or more; this patient may need a different biologic")}),
    dict(patient_id="SYN-AS-0003", display_name="Ethan Brooks", sex="male", birth_date="2009-09-07",
         disease="asthma", icd10="J45.40", requested_drug="Xolair", payer="Cigna",
         plan_type="Commercial", record_id="xolair__cigna__commercial", request_date="2021-10-01",
         scenario="No lung function test in the chart", evaluated=False,
         answers={
             "asthma.med.ne.initial.age_requirement": leaf("Met", "VALUE_OK",
                 "12 years old on the request date (needs 6 or older)",
                 [ev("Patient", "pat-as-03", "birthDate", "2009-09-07", "Date of birth")]),
             "asthma.med.ne.initial.fev1": leaf("Missing", "OUTSIDE_WINDOW",
                 "Last FEV1 is from March 2018, outside the 12-month window",
                 [ev("Observation", "obs-fev1-31", "valueQuantity", "2018-03-12", "FEV1 % predicted", 74, "%")],
                 "Spirometry (FEV1 % predicted) within 12 months of the request"),
             "asthma.med.ne.initial.fev1_fvc": leaf("Missing", "NO_DATA",
                 "No FEV1/FVC ratio in the chart", [],
                 "FEV1/FVC ratio from the same spirometry test")}),
]


def age_on(birth, date):
    by, bm, bd = map(int, birth.split("-"))
    y, m, d = map(int, date.split("-"))
    return y - by - ((m, d) < (bm, bd))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matcher", required=True, help="path to the sakina_matcher folder")
    args = ap.parse_args()
    os.makedirs(os.path.join(OUT, "evaluations"), exist_ok=True)

    patients = []
    for n, p in enumerate(PATIENTS, start=1):
        defaults = CIMZIA_OK if p["disease"] == "ra" else XOLAIR_OK
        e = build_eval(args.matcher, n, p, p["record_id"], p["disease"], p["answers"], defaults)
        json.dump(e, open(os.path.join(OUT, "evaluations", p["patient_id"] + ".json"), "w",
                          encoding="utf-8"), indent=1, ensure_ascii=False)
        summary = {k: v for k, v in p.items() if k not in ("answers", "evaluated")}
        summary["age"] = age_on(p["birth_date"], p["request_date"])
        summary["last_evaluation"] = None
        if p["evaluated"]:
            summary["last_evaluation"] = {k: e[k] for k in (
                "evaluation_id", "created_at", "root_result", "root_result_if_attested", "decision")}
        patients.append(summary)
        print(f"{p['patient_id']:12} {e['root_result']:9} if signed: {e['root_result_if_attested']:9} {e['decision']}")
    json.dump(patients, open(os.path.join(OUT, "patients.json"), "w", encoding="utf-8"), indent=1)

    records = []
    for path in sorted(glob.glob(os.path.join(args.matcher, "normalized", "*__*.json"))):
        rec = json.load(open(path, encoding="utf-8"))
        all_leaves = [lf for i in rec["indications"] for cs in i["criteria_sets"] for lf in leaves(cs["root"])]
        records.append({
            "record_id": rec["record_id"], "drug": rec["drug"], "payer": rec["payer"],
            "plan_type": rec["record_id"].split("__")[-1].replace("_", " ").title(),
            "status": rec["status"],
            "diseases": sorted({i["disease"] for i in rec["indications"] if i["disease"]}),
            "indication_count": len(rec["indications"]),
            "criteria_count": len(all_leaves),
            "needs_review_count": sum(1 for lf in all_leaves if lf.get("needs_review")),
            "has_patients": rec["record_id"] in {p["record_id"] for p in PATIENTS},
        })
    json.dump(records, open(os.path.join(OUT, "rule_records.json"), "w", encoding="utf-8"), indent=1)
    print(f"{len(records)} rule records, {len(patients)} patients")


if __name__ == "__main__":
    main()
