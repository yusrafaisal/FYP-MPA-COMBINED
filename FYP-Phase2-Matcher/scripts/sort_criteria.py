"""Sort every criterion of every rule record into one of 13 check types. No API, no internet.

What it does, in plain words
  1. Reads each rule record JSON (the policy rules for one drug + one insurer).
  2. For every criterion (one requirement, e.g. "patient is 18 or older"), it decides which kind
     of check it is (age, diagnosis, prior drug, lab value, ...) and pulls out the details the
     matcher needs (which drugs, which lab code, which number, how many days).
  3. Applies the hand fixes in normalized/manual_fixes.json (written by Claude/the team).
  4. Writes one file per record to normalized/<record_id>.json, plus normalized/review_report.csv
     listing every criterion that a person should look at.

Run (from the sakina_matcher folder):
    python scripts/sort_criteria.py --repo PATH_TO_FYP_REPO

Nothing here calls an AI. The lookup lists live in vocab/vocab.json; edit them and rerun.
"""
import argparse, copy, csv, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

CHECKS = ["diagnosis", "age", "prescriber_specialty", "prior_therapy", "current_therapy",
          "no_concurrent_drug", "lab_threshold", "event_count", "procedure", "dosing",
          "response", "attestation", "other"]

TYPE_TO_CHECK = {
    "diagnosis": "diagnosis",
    "age_requirement": "age",
    "prescriber_specialty": "prescriber_specialty",
    "step_therapy": "prior_therapy",
    "prior_biologic_exposure": "prior_therapy",
    "currently_on_drug": "current_therapy",
    "required_concomitant_therapy": "current_therapy",
    "combination_exclusion": "no_concurrent_drug",
    "screening_or_lab": "lab_threshold",
    "procedure_requirement": "procedure",
    "dosing_per_fda_label": "dosing",
    "positive_clinical_response": "response",
    "attestation": "attestation",
}

WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "twelve": 12}


# ---------------------------------------------------------------- loading
def load_records(repo):
    """One file per record. A copy directly in claude-generated/ wins over one in a subfolder."""
    chosen = {}
    for f in sorted(glob.glob(os.path.join(repo, "claude-generated", "**", "*.json"), recursive=True)):
        stem = os.path.basename(f)[:-5]
        top = os.path.dirname(f) == os.path.join(repo, "claude-generated")
        if stem not in chosen or top:
            chosen[stem] = f
    return chosen


# ---------------------------------------------------------------- small text helpers
def low(s):
    return (s or "").lower()


def all_strings(x):
    """Every string inside a parameters object, flattened."""
    if isinstance(x, str):
        return [x]
    if isinstance(x, list):
        return [s for i in x for s in all_strings(i)]
    if isinstance(x, dict):
        return [s for v in x.values() for s in all_strings(v)]
    return []


def word_in(word, text):
    return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None


def num(s):
    s = s.strip().lower()
    return int(s) if s.isdigit() else WORD_NUM.get(s)


def duration_days(text, units="month|week|day"):
    """'at least 3 consecutive months', '3-month trial', '4 weeks', '≥ 6 weeks' -> days."""
    m = re.search(r"(\d+|one|two|three|four|six|twelve)[\s-]*(?:consecutive\s+)?(" + units + r")s?", text)
    if not m:
        return None
    n = num(m.group(1))
    return None if n is None else n * {"month": 30, "week": 7, "day": 1}[m.group(2)]


def lookback_days(text, p):
    if p.get("lookback_months"):
        return int(p["lookback_months"]) * 30 + (5 if int(p["lookback_months"]) == 12 else 0)
    if p.get("lookback_years"):
        return int(p["lookback_years"]) * 365
    if re.search(r"(previous|past|prior|last)\s+(year|12 months)|within the past 12 months|in the previous year", text):
        return 365
    return None


def min_count(text, p):
    for k in ("min_count", "required_count", "required_prior_agents_count", "min_agents_tried", "min_classes_failed"):
        if isinstance(p.get(k), int):
            return p[k]
    m = re.search(r"(one|two|three|\d+)\s+(or more|of the following)", text)
    if m:
        return num(m.group(1))
    return None


# ---------------------------------------------------------------- vocab lookups
class Vocab:
    def __init__(self, path):
        self.v = json.load(open(path, encoding="utf-8"))
        self.drugs = self.v["drugs"]
        self.classes = self.v["classes"]
        self.phrases = {k: c for k, c in self.v["class_phrases"].items() if not k.startswith("_")}
        # longest names first so "fluticasone / salmeterol" wins over "fluticasone"
        self.name_index = sorted(((n.lower(), ing) for ing, d in self.drugs.items() for n in d["names"]),
                                 key=lambda t: -len(t[0]))

    def disease_of(self, indication_name):
        n = low(indication_name)
        for key, d in self.v["diseases"].items():
            if any(k in n for k in d["indication_name_keywords"]) and not any(k in n for k in d["exclude_keywords"]):
                return key
        return None

    def ingredient(self, name):
        n = low(name)
        for nm, ing in self.name_index:
            if word_in(nm, n):
                return ing
        return None

    def find_drugs(self, texts, disease):
        """Drug ingredients named in the texts, plus whole classes named by a phrase."""
        found, classes = [], []
        for t in texts:
            t = low(t)
            masked = t
            for nm, ing in self.name_index:
                if word_in(nm, masked):
                    if ing not in found:
                        found.append(ing)
                    masked = re.sub(re.escape(nm), " ", masked)
            for ph, cls in sorted(self.phrases.items(), key=lambda kv: -len(kv[0])):
                if ph in t:
                    if cls == "BIOLOGIC":
                        cls = self.v["diseases"].get(disease, {}).get("biologic_class")
                    if cls and cls not in classes:
                        classes.append(cls)
        members = [d for c in classes for d in self.classes.get(c, [])]
        drugs = list(dict.fromkeys(found + members))
        return drugs, classes

    def nucc(self, names):
        codes, unknown = [], []
        for n in names:
            key = low(n).strip()
            hit = None
            for k, c in self.v["specialties"].items():
                if not k.startswith("_") and (k in key or key in k):
                    hit = c
            if hit is None:
                unknown.append(n)
            else:
                codes += hit
        return list(dict.fromkeys(codes)), unknown

    def measure(self, name):
        n = low(name).replace(" ", "")
        for k, m in self.v["measures"].items():
            if k.startswith("_"):
                continue
            if k.lower().replace(" ", "") == n:
                return k, m
        return None, None


# ---------------------------------------------------------------- per check type
def icd_prefixes(indication):
    out = []
    for c in indication.get("icd10_codes") or []:
        code = (c.get("code") if isinstance(c, dict) else str(c)).split("-")[0].strip()
        if code:
            out.append(code[:3])
    return sorted(set(out))


def p_diagnosis(leaf, ctx, V, notes, review):
    text, p = low(leaf["description"]), leaf.get("parameters") or {}
    dis = ctx["disease"]
    prefixes = icd_prefixes(ctx["indication"])
    dz = V.v["diseases"].get(dis, {})
    if not prefixes and dz:
        prefixes = dz["icd10_prefixes"]
        notes.append("record has no ICD-10 list for this indication; used the disease default " + "/".join(prefixes))
    if not prefixes:
        review.append("no ICD-10 codes for this indication")
    sev_text = low(p.get("severity_qualifier")) + " " + text
    sev = None
    if dis == "ra" and re.search(r"moderate(ly)?\s+to\s+severe(ly)?", sev_text):
        sev = V.v["severity_rules"]["ra|moderately to severely active"]
    elif dis == "asthma" and re.search(r"moderate\s+to\s+severe", sev_text):
        sev = V.v["severity_rules"]["asthma|moderate to severe"]
    elif dis == "asthma" and "severe asthma" in sev_text:
        sev = V.v["severity_rules"]["asthma|severe"]
    elif re.search(r"moderate|severe|active", sev_text) and dis:
        review.append("severity wording not mapped to a chart rule")
    dur = None
    if re.search(r"for at least|≥|for\s+\d", text):
        dur = duration_days(text)
    return {"icd10_prefixes": prefixes, "snomed": dz.get("snomed", []), "severity_rule": sev, "min_duration_days": dur}


def p_age(leaf, ctx, V, notes, review):
    p = leaf.get("parameters") or {}
    text = low(leaf["description"])
    op, val = None, None
    if "operator" in p and "value" in p:
        op, val = p["operator"], p["value"]
    else:
        for k in ("min_age", "minimum_age", "min_age_years", "age_years_min"):   # age_years_min: the key Phase 1's prompt asks for
            if p.get(k) is not None:
                op, val = "gte", p[k]
    if val is None:
        m = re.search(r"(\d+)\s*[- ]?years?", text)   # "6 years", "1 year", "6-year"
        if m:
            op, val = "gte", int(m.group(1))
    if val is None:
        review.append("age number not found")
    return {"op": op, "value": val, "unit": "years"}


def p_specialty(leaf, ctx, V, notes, review):
    names = (leaf.get("parameters") or {}).get("accepted_specialties") or ctx["indication"].get("prescriber_specialties_accepted") or []
    codes, unknown = V.nucc(names)
    if not names:
        review.append("no specialty list")
    if unknown:
        review.append("specialty with no code: " + ", ".join(unknown))
    return {"specialties": names, "nucc": codes}


def drug_texts(leaf):
    return [leaf["description"]] + all_strings(leaf.get("parameters") or {})


def p_prior(leaf, ctx, V, notes, review):
    p, text = leaf.get("parameters") or {}, low(leaf["description"])
    drugs, classes = V.find_drugs(drug_texts(leaf), ctx["disease"])
    own = ctx["requested_drug"]
    if own in drugs and classes:
        drugs.remove(own)
        notes.append("removed the requested drug itself from the list")
    if not drugs:
        review.append("no drug or drug class recognised")
    days = p.get("min_trial_days")
    if days is None and p.get("min_months"):
        days = int(p["min_months"]) * 30
    if days is None:
        days = duration_days(text, "month|week")
    out = {"drugs": drugs, "drug_classes": classes,
           "min_count": min_count(text, p) or 1,
           "min_days": days,
           "at_max_dose": bool(p.get("at_max_dose_required")) or bool(re.search(r"maxim|high.?dose", text)),
           "lookback_days": lookback_days(text, p),
           "intolerance_counts": bool(p.get("contraindication_excuses_trial")) or bool(re.search(r"intoleran|contraindicat|side effect", text))}
    # The policy words a dose level ("high-dose", "maximum") but nothing in vocab.json can check a dose for these drugs
    # (not an inhaled steroid with a dose table, and no max_dose_mg_week). The word would be dropped silently, so the matcher
    # must not give a confident answer: engine.py turns "wording_flags" into Unclear (manual review).
    if out["at_max_dose"] and drugs and not any(d in V.classes["ICS"] for d in drugs) and not any(V.drugs.get(d, {}).get("max_dose_mg_week") for d in drugs):
        why = "the policy words a dose level ('high-dose' / 'maximum') but there is no dose rule for these drugs, so the dose cannot be checked: manual review"
        out["wording_flags"] = [why]
        review.append(why)
    # "preferred infliximab (Avsola, Inflectra or Renflexis)": only the products the policy names count, not every infliximab
    if re.search(r"\bpreferred\b", text) and len(drugs) == 1:   # one drug only: lists of several preferred drugs (Humana) stay as they are
        named = [n for n, ing in V.name_index if ing in drugs and n != ing and word_in(n, text)]
        if named and re.search(r"preferred\s+(?:\w+\s+){0,2}" + re.escape(drugs[0]), text):
            out["products"] = sorted(set(named), key=text.index)
            notes.append("'preferred' product(s) named in the policy: only " + ", ".join(out["products"]) + " count (not the other brands of the same drug)")
    return out


def p_current(leaf, ctx, V, notes, review):
    p, text = leaf.get("parameters") or {}, low(leaf["description"])
    drugs, classes = V.find_drugs(drug_texts(leaf), ctx["disease"])
    if not drugs and ctx["requested_drug"] and re.search(r"currently on|previously received|established on therapy|already received|on therapy", text):
        drugs = [ctx["requested_drug"]]
        notes.append("drug = the requested drug")
    if "ICS" in classes and re.search(r"ics-containing|inhaled corticosteroid", text):
        drugs = list(V.classes["ICS"])
        notes.append("ICS-containing: only inhaled-steroid products count, not LABA on its own")
    own = ctx["requested_drug"]
    if own in drugs and len(drugs) > 1 and re.search(r"concomitant|in combination|during|while on", text):
        drugs.remove(own)
        notes.append("removed the requested drug: the criterion is about a drug taken alongside it")
    if not drugs:
        review.append("no drug recognised")
    days = None
    for k in ("min_therapy_duration_months", "min_months_on_therapy", "min_prior_therapy_months"):
        if p.get(k):
            days = int(p[k]) * 30
    if days is None and re.search(r"at least|for\s+\d", text):
        days = duration_days(text, "month|week")
    only_own = bool(drugs) and drugs == [own]
    if only_own:
        notes.append("requested drug: only doses/orders dated BEFORE the request count (the request itself never proves this)")
    return {"drugs": drugs, "drug_classes": classes, "min_days": days,
            "before_request_only": only_own,
            "waiver_if_intolerant": bool(p.get("waiver_if_contraindicated_or_intolerant"))
                                    or bool(re.search(r"unless[^.;]{0,60}(contraindicat|intoleran)", text))}


def p_no_concurrent(leaf, ctx, V, notes, review):
    p = leaf.get("parameters") or {}
    drugs, classes = V.find_drugs(drug_texts(leaf), ctx["disease"])
    allowed = [V.ingredient(a) for a in p.get("allowed_concurrent") or []]
    if "conventional synthetic dmards are allowed" in low(leaf["description"]):
        allowed += V.classes["csDMARD"]
    allowed = [a for a in allowed if a]
    own = ctx["requested_drug"]
    drugs = [d for d in drugs if d != own and d not in allowed]
    if not drugs:
        dz = V.v["diseases"].get(ctx["disease"], {})
        if dz.get("biologic_class"):
            drugs = [d for d in V.classes[dz["biologic_class"]] if d != own]
            notes.append("empty exclusion list; used the disease's biologic list")
        else:
            review.append("no excluded drug recognised")
    text = low(leaf["description"])
    if re.search(r"biologic", text):
        # Conventional DMARDs (methotrexate...) are neither biologics nor "targeted synthetic" drugs, so they are never meant by this wording.
        if not re.search(r"conventional|csdmard|dmard|methotrexate", text) or re.search(r"(?:does|do) not exclude|not excluded|(?:are|is) allowed", text):
            cs = set(V.classes.get("csDMARD", []))
            if cs & set(drugs):
                drugs = [d for d in drugs if d not in cs]
                classes = [c for c in classes if c != "csDMARD"]
                notes.append("conventional DMARDs removed from the exclusion: the policy names biologics / targeted drugs only")
        # "other biologics" (and nothing about targeted / small-molecule / JAK pills): the small-molecule pills are not biologics.
        sm = set(V.classes.get("targeted_small_molecules", []))
        expanded = list(drugs)
        for c in classes:
            expanded += [d for d in V.classes.get(c, []) if d != own and d not in allowed]
        if sm & set(expanded) and not re.search(r"targeted|small.molecule|synthetic|\bjak|janus|oral", text):
            drugs = [d for d in dict.fromkeys(expanded) if d not in sm]
            classes = []
            notes.append("policy says 'biologics': small-molecule pills (JAK inhibitors, apremilast, deucravacitinib, S1P modulators) are not biologics, so they are not in the exclusion list")
    return {"drugs": drugs, "drug_classes": classes, "allowed": sorted(set(allowed))}


LAB_RULES = [
    # (pattern in text, measure, op, value-extractor or fixed value)
    (r"fev1\s*/\s*(forced vital capacity|fvc)|fev1/fvc", "FEV1_FVC", "lt", 80),
    (r"fev1\)?\s*(<|less than)\s*80\s*%|fev1[^.]*?(<|less than)\s*80\s*%", "FEV1_PCT", "lt", 80),
    (r"act\b[^.]*?(<|less than)\s*20|asthma control test[^.]*?less than\s*20", "ACT", "lt", 20),
]


def p_lab(leaf, ctx, V, notes, review):
    p, text = leaf.get("parameters") or {}, low(leaf["description"])
    out = {"measure": None, "loinc": [], "op": None, "value": None, "value_max": None, "unit": None, "timing": "latest_before_as_of"}
    if "ige" in text and re.search(r"skin|prick", text):
        return None  # handled as a procedure (skin test)
    if re.search(r"in vitro|blood test for a specific|specific ige", text) and not re.search(r"\d+\s*iu", text):
        out.update(measure="IGE_SPECIFIC", op="gte", value=0.35, unit="kU/L")
    elif "ige" in text or p.get("min_ige_iu_ml") or p.get("min_IgE_level"):
        lo = p.get("min_ige_iu_ml") or p.get("min_IgE_level")
        m = re.search(r"(≥|>=|greater than or equal to|at least)\s*(\d+)\s*iu", text)
        lo = lo or (int(m.group(2)) if m else None)
        hi = p.get("max_ige_iu_ml")
        m = re.search(r"(≤|<=|less than or equal to)\s*(\d+)\s*iu", text)
        hi = hi or (int(m.group(2)) if m else None)
        out.update(measure="IGE_TOTAL", op="gte", value=lo, value_max=hi, unit="IU/mL", timing="baseline_before_as_of")
        if hi is None and re.search(r"(?:do|does) not exceed|dosing recommendation", text):
            out["upper_limit_unstated"] = True   # the policy gives an upper limit but no number: shown to the reviewer, never guessed
            notes.append("policy also says IgE must not exceed the manufacturer's dosing recommendations (no number given); the dosing criterion checks the IgE range of the label table")
    elif re.search(r"12\s*%.*200\s*ml|200\s*ml.*12\s*%", text):
        out.update(measure="BD_REVERSIBILITY", op="bd_reversibility", value=None)
        notes.append("bronchodilator response: post FEV1 - pre FEV1 >= 0.2 L and >= 12%")
        # "Patients 6 to 11 years of age are not required to have an increase of at least 200 mL" (Phase 1 keeps it in age_specific_requirement)
        extra = " ".join(low(x) for x in all_strings(p))
        w = re.search(r"(\d+)\s*(?:to|-|–)\s*(\d+)\s*years[^.]{0,80}not required[^.]{0,60}?(\d+)\s*ml", extra)
        if w and int(w.group(3)) == 200:
            out.update(min_pct_increase=12, min_ml_increase=200, ml_rule_waived_below_age=int(w.group(2)) + 1)
            notes.append(f"ages {w.group(1)} to {w.group(2)}: only the 12% rise is needed, not the 200 mL (policy note)")
        elif not w:
            # Phase 1 may also keep the same exception as numbers (volume_exception_age_years_min/max, volume_increase_ml_min, value_min).
            # Only values the record itself states are used; nothing is assumed when one of them is missing.
            lo_a, hi_a = p.get("volume_exception_age_years_min"), p.get("volume_exception_age_years_max")
            ml, pct = p.get("volume_increase_ml_min"), p.get("value_min")
            if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lo_a, hi_a, ml, pct)):
                out.update(min_pct_increase=pct, min_ml_increase=ml, ml_rule_waived_below_age=int(hi_a) + 1)
                notes.append(f"ages {int(lo_a)} to {int(hi_a)}: only the {pct}% rise is needed, not the {ml} mL (policy note)")
    else:
        for pat, meas, op, val in LAB_RULES:
            if re.search(pat, text):
                out.update(measure=meas, op=op, value=val)
                break
    if out["measure"] is None:
        return None
    _, m = V.measure(out["measure"])
    out["loinc"] = (m or {}).get("loinc", [])
    if out["measure"] in ("FEV1_PCT", "FEV1_FVC", "ACT"):
        out["unit"] = (m or {}).get("unit")
    if "lower limit of normal" in text:
        notes.append("'lower limit of normal' approximated as FEV1/FVC < 80%")
    if "consistently" in text:
        notes.append("'consistently' read as: latest value before the request date")
    if out["value"] is None and out["op"] != "bd_reversibility":
        review.append("lab threshold not found")
    return out


def p_event(leaf, ctx, V, notes, review):
    p, text = leaf.get("parameters") or {}, low(leaf["description"])
    events = []
    if re.search(r"corticosteroid|steroid|burst", text):
        events.append({"kind": "medication", "drugs": V.classes["systemic_corticosteroids"]})
    if re.search(r"hospitali|inpatient|admission", text):
        events.append({"kind": "encounter", "type": "INPATIENT"})
    if re.search(r"emergency|\bed\b|\bed visit|er visit|emergency room", text):
        events.append({"kind": "encounter", "type": "ED"})
    if re.search(r"urgent care|unscheduled", text):
        events.append({"kind": "encounter", "type": "URGENT_CARE"})
    if not events:
        review.append("no event kind recognised")
    lb = lookback_days(text, p)
    if lb is None:
        notes.append("no time window in the policy text; matcher uses all history before the request")
    return {"events": events, "min_count": min_count(text, p) or 1, "lookback_days": lb,
            "min_duration_days": p.get("min_duration_days") or p.get("min_duration_days_each")}


def p_procedure(leaf, ctx, V, notes, review):
    text = low(leaf["description"])
    if re.search(r"skin|prick", text):
        return {"procedure": "SKIN_PRICK_TEST", "snomed": V.v["procedures"]["SKIN_PRICK_TEST"]["snomed"]}
    review.append("procedure has no code in vocab")
    return {"procedure": leaf["description"][:80], "snomed": []}


def p_dosing(leaf, ctx, V, notes, review):
    p = leaf.get("parameters") or {}
    drug = ctx["requested_drug"]
    text = low(leaf["description"])
    m = re.search(r"(?:every|once every|q)\s*(\d+)\s*(week|wk)", text)
    if p.get("max_dose_mg") and m:
        # the policy states its own limit: check that, not the full FDA label
        return {"drug": drug, "rule": "max_dose_and_interval", "max_dose_mg": p["max_dose_mg"],
                "min_interval_days": int(m.group(1)) * 7, "policy_text": leaf["description"]}
    rule = V.v["dosing_rules"].get(drug)
    if not rule:
        review.append("no dosing rule for this drug")
    return {"drug": drug, "rule": rule, "max_dose_mg": p.get("max_dose_mg"), "policy_text": leaf["description"]}


RESPONSE_WORDS = [
    (r"fev1", "FEV1_PCT"),
    (r"rescue", "ACT_RESCUE"),
    (r"exacerbation", "EXACERBATIONS"),
    (r"symptom|controlled|improved", None),   # disease default
]


def p_response(leaf, ctx, V, notes, review):
    p, text = leaf.get("parameters") or {}, low(leaf["description"])
    dz = V.v["diseases"].get(ctx["disease"], {})
    measures = []
    for m in p.get("accepted_measures") or []:
        k, _ = V.measure(m)
        if k and k not in measures:
            measures.append(k)
    if not measures:
        for pat, meas in RESPONSE_WORDS:
            if re.search(pat, text):
                measures = [meas] if meas else list(dz.get("default_response_measures", []))
                break
    if not measures and dz:
        measures = list(dz.get("default_response_measures", []))
        notes.append("general 'positive response': used the disease's usual score")
    if not measures:
        review.append("no response measure")
    loinc = {m: V.v["measures"].get(m, {}).get("loinc", []) for m in measures}
    no_code = [m for m in measures if m != "EXACERBATIONS" and not loinc.get(m)]
    if no_code and len(no_code) == len(measures):
        review.append("response measures have no LOINC code in vocab: " + ", ".join(no_code))
    return {"measures": measures, "loinc": loinc, "compare": "baseline_before_start_vs_latest_after_start"}


HANDLERS = {"diagnosis": p_diagnosis, "age": p_age, "prescriber_specialty": p_specialty,
            "prior_therapy": p_prior, "current_therapy": p_current, "no_concurrent_drug": p_no_concurrent,
            "lab_threshold": p_lab, "event_count": p_event, "procedure": p_procedure, "dosing": p_dosing,
            "response": p_response, "attestation": lambda *a: {}, "other": lambda *a: {}}


# ---------------------------------------------------------------- deciding the check type
NOT_IN_CHART = (r"exercise challenge|bronchial challenge|worsens upon tapering|as determined by the prescriber|under an active .* prior auth|do not apply if|step therapy requirements"
                r"|in fev1 between (?:prescriber )?visits|in fev1 from baseline to after")   # FEV1 change between visits / after treatment: our charts only hold FEV1 before and after a bronchodilator (Sakina)
# a line that says the step-therapy (or other) requirements do not apply to some requests: a waiver, never a requirement itself
WAIVER = r"(?:requirements?|criteria|step therapy)[^.]{0,40}\b(?:do|does|is|are) not (?:apply|required)|requirements? (?:is|are) waived"


def choose_check(leaf, ctx, V):
    t, text = leaf.get("criterion_type"), low(leaf["description"])
    check = TYPE_TO_CHECK.get(t, "other")
    why = None
    if t in ("diagnosis", "other") and re.search(r"exacerbation|burst|emergency|\bed\b|inpatient|hospitali|urgent", text):
        check, why = "event_count", "diagnosis text describes counted events"
    if t == "screening_or_lab" and "ige" in text and re.search(r"skin|prick", text):
        check, why = "procedure", "skin test is a procedure in the chart"
    if t == "procedure_requirement" and re.search(r"prescribed", text):
        check, why = "prior_therapy", "'prescribed X' is a medication check"
    if t == "attestation" and not re.search(r"attest|will |deemed|plan|caregiver|avoidant|following a known", text):
        drugs, _ = V.find_drugs(drug_texts(leaf), ctx["disease"])
        if drugs:
            check = "current_therapy" if re.search(r"being used|in combination with|continue|concomitant|during\b|while (?:on|taking|receiving)", text) else "prior_therapy"
            why = "labelled attestation but names medications the chart has"
    if t == "currently_on_drug" and re.search(r"chronic|dependent", text) and re.search(r"steroid", text):
        check, why = "other", "chronic/dependent oral steroid use is not generated in our charts and the policy gives no length (decided with Sakina 9 Dec)"
    if t == "step_therapy" and re.search(r"concomitant|must be on .{0,40}(?:during|while)", text):
        check, why = "current_therapy", "'concomitant' / 'during therapy' means taken now, alongside the requested drug"
    if t == "step_therapy" and re.search(r"continues? to receive", text):
        check, why = "current_therapy", "'continues to receive' means taking it now"
    if t in ("step_therapy",) and text.startswith("patient has a contraindication"):
        check, why = "other", "contraindication is not a structured chart item"
    if re.search(NOT_IN_CHART, text) and check not in ("attestation",):
        if "as determined by the prescriber" in text and check == "response":
            pass  # keep response; use the disease's usual score
        else:
            check, why = "other", "not something the synthetic chart records"
    return check, why


# ---------------------------------------------------------------- main
def sort_leaf(leaf, ctx, V):
    notes, review = [], []
    check, why = choose_check(leaf, ctx, V)
    if why:
        notes.append(f"check type changed from {leaf.get('criterion_type')}: {why}")
    params = HANDLERS[check](leaf, ctx, V, notes, review)
    if params is None:          # lab parser gave up -> procedure or other
        if check == "lab_threshold" and re.search(r"skin|prick", low(leaf["description"])):
            check, params = "procedure", p_procedure(leaf, ctx, V, notes, review)
        else:
            check, params = "other", {}
            notes.append("lab/test not recognised; treated as not in the chart")
    decided = bool(why) and check == "other" and any(w in why for w in ("synthetic chart records", "not generated in our charts", "not a structured chart item"))
    if check == "other" and not decided:
        review.append("no automatic check: result will be Missing until handled")
    return check, params, notes, review


def make_leaf(node, key, check, params, notes, review, ctx):
    leaf = {"node_type": "criterion", "key": key, "criterion_id": node["criterion_id"],
            "text": node["description"], "original_type": node.get("criterion_type"),
            "chart_fact_key": node.get("chart_fact_key"),
            "check": check, "params": params, "applies_when": None,
            "needs_review": bool(review), "review_reasons": review, "notes": notes,
            "filled_by": "script", "in_scope": ctx["in_scope"]}
    if review and not ctx["in_scope"]:
        # A condition the matcher does not score (only RA and asthma patients exist): nobody needs to decide this now.
        # The reasons are kept (deferred_reasons, notes, review_report.csv) and come back as real flags the day the disease is in scope.
        leaf.update(needs_review=False, review_reasons=[], deferred_reasons=list(review))
        leaf["notes"] = list(notes) + ["not reviewed, condition outside the matcher's scope: " + "; ".join(review)]
    return leaf


def apply_fix(leaf, fix):
    """Hand fix from manual_fixes.json. Returns the leaf, or an OR group if the fix splits it."""
    why = fix.get("why", "")
    if "split_any" in fix:
        kids = []
        for n, part in enumerate(fix["split_any"]):
            k = dict(leaf, key=f'{leaf["key"]}.{chr(97 + n)}', check=part["check"], params=part.get("params", {}),
                     notes=["hand fix (part of a split): " + why], needs_review=False, review_reasons=[],
                     filled_by="claude", text=part.get("text", leaf["text"]))
            kids.append(k)
        return {"node_type": "group", "operator": "ANY", "label": "split by hand: " + leaf["text"][:60],
                "children": kids}, kids
    if "check" in fix:
        leaf["check"] = fix["check"]
        leaf["params"] = {}
    if "params" in fix:
        leaf["params"] = fix["params"] if fix.get("replace_params", True) else {**leaf["params"], **fix["params"]}
    if "applies_when" in fix:
        leaf["applies_when"] = fix["applies_when"]
    leaf["notes"].append("hand fix: " + why)
    leaf["needs_review"] = bool(fix.get("still_needs_review", False))
    leaf["review_reasons"] = [why] if leaf["needs_review"] else []
    leaf["filled_by"] = "claude"
    return leaf, [leaf]


def auto_split(leaf, ctx, V):
    """'positive skin test or in vitro test for allergen-specific IgE' is two different chart facts joined by OR.
    One leaf can hold one check, so split it into an ANY group of a skin-test procedure and a blood-test lab (what manual_fixes.json did by hand).
    Returns the group, or None when the line is not that kind of line."""
    text = low(leaf["text"])
    if not (re.search(r"skin\s+(?:prick\s+)?test", text) and re.search(r"in vitro|blood test|serum", text) and "ige" in text):
        return None
    parts = [("procedure", "positive skin test for allergen-specific IgE"), ("lab_threshold", "positive in vitro test for allergen-specific IgE")]
    kids = []
    for n, (check, desc) in enumerate(parts):
        fake = {"description": desc, "parameters": {}, "criterion_type": leaf.get("original_type")}
        notes, review = [], []
        params = HANDLERS[check](fake, ctx, V, notes, review)
        kids.append(dict(leaf, key=f'{leaf["key"]}.{chr(97 + n)}', check=check, params=params or {}, text=desc,
                         notes=["split from one line that says 'skin test or in vitro test': " + leaf["text"][:70]] + notes,
                         needs_review=bool(review), review_reasons=review, filled_by="script"))
    return {"node_type": "group", "operator": "ANY", "label": "split by script: " + leaf["text"][:60], "children": kids}, kids


def walk(node, ctx, V, out_rows, seen):
    if node.get("node_type") == "criterion":
        key = f'{ctx["indication"]["indication_id"]}|{ctx["set"].get("tier")}|{ctx["set"].get("therapy_phase")}|{node["criterion_id"]}'
        if key in seen:
            seen[key] += 1
            key = f"{key}#{seen[key]}"
        else:
            seen[key] = 1
        check, params, notes, review = sort_leaf(node, ctx, V)
        leaf = make_leaf(node, key, check, params, notes, review, ctx)
        fix = ctx["fixes"].get(key) or ctx["fixes"].get(node["criterion_id"])
        if fix:
            ctx["used_fixes"].add(key if key in ctx["fixes"] else node["criterion_id"])
            out, leaves = apply_fix(leaf, fix)
            out_rows.extend(leaves)
            return out
        if re.search(WAIVER, low(node["description"])):
            # "the step therapy requirements do not apply if ...": not a requirement, so it can never block (shown as Not Applicable)
            leaf.update(check="other", params={}, applies_when={"never": True}, needs_review=False, review_reasons=[], filled_by="script")
            leaf["notes"].append("waiver, not a requirement: shown as Not Applicable")
        else:
            split = auto_split(leaf, ctx, V) if ctx["in_scope"] else None
            if split:
                out_rows.extend(split[1])
                return split[0]
        out_rows.append(leaf)
        return leaf
    if node.get("node_type") == "select_by":
        # A fork such as Part B / Part D: one branch applies depending on the request, and the chart does not say which.
        # It becomes an 'any one of' group whose label contains "by request type"; the matcher (engine.py, ROUTE_GROUP_MARKER)
        # already judges that kind of group: every route met = Met, no route met = Not Met, only some met = manual review.
        branches = [(name, b) for name, b in (node.get("branches") or {}).items() if isinstance(b, dict)]
        return {"node_type": "group", "operator": "ANY",
                "label": f"{' or '.join(n.replace('_', ' ') for n, _ in branches)} requirements, by request type",
                "children": [walk(b, ctx, V, out_rows, seen) for _, b in branches]}
    return {"node_type": "group", "operator": node.get("operator", "ALL"), "label": node.get("label"),
            "children": [walk(c, ctx, V, out_rows, seen) for c in node.get("children") or []]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="path to the FYP repo (the folder that has claude-generated/)")
    ap.add_argument("--out", default=os.path.join(ROOT, "normalized"))
    ap.add_argument("--vocab", default=os.path.join(ROOT, "vocab", "vocab.json"))
    ap.add_argument("--fixes", default=os.path.join(ROOT, "normalized", "manual_fixes.json"))
    a = ap.parse_args()

    V = Vocab(a.vocab)
    fixes = json.load(open(a.fixes, encoding="utf-8")) if os.path.exists(a.fixes) else {}
    os.makedirs(a.out, exist_ok=True)
    report = []
    for rid, path in load_records(a.repo).items():
        rec = json.load(open(path, encoding="utf-8"))
        svc = rec.get("service", {})
        requested = V.ingredient(svc.get("generic_name", "")) or V.ingredient(svc.get("drug_name", ""))
        rows, inds = [], []
        rec_fixes = {k: v for k, v in (fixes.get(rid) or {}).items() if not k.startswith("_")}
        used = set()
        for ind in rec.get("indications", []):
            disease = V.disease_of(ind.get("indication_name"))
            has_mn = any(s.get("tier") == "medically_necessary" for s in ind.get("criteria_sets", []))
            sets = []
            for s in ind.get("criteria_sets", []):
                in_scope = disease in ("ra", "asthma") and (s.get("tier") == "medically_necessary" or not has_mn)
                ctx = {"indication": ind, "set": s, "disease": disease, "requested_drug": requested,
                       "in_scope": in_scope, "fixes": rec_fixes, "used_fixes": used}
                sets.append({"tier": s.get("tier"), "therapy_phase": s.get("therapy_phase"), "in_scope": in_scope,
                             "root": walk(s["root"], ctx, V, rows, {})})
            inds.append({"indication_id": ind.get("indication_id"), "indication_name": ind.get("indication_name"),
                         "disease": disease, "icd10_codes": [(c.get("code") if isinstance(c, dict) else str(c)) for c in ind.get("icd10_codes") or []],
                         "criteria_sets": sets})
        for k in set(rec_fixes) - used:
            print(f"  WARNING: hand fix {rid} / {k} matched no criterion", file=sys.stderr)
        out = {"format": "sorted_rule_record/v1", "record_id": rid,
               "record_id_inside_file": rec.get("record_id"),
               "source_file": os.path.relpath(path, a.repo).replace("\\", "/"),
               "drug": svc.get("drug_name"), "requested_ingredient": requested,
               "payer": rec.get("payer", {}).get("payer_name"), "status": rec.get("status"),
               "indications": inds}
        json.dump(out, open(os.path.join(a.out, rid + ".json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        for r in rows:
            report.append({"record": rid, "key": r["key"], "in_scope": r["in_scope"], "check": r["check"],
                           "original_type": r["original_type"], "needs_review": r["needs_review"],
                           "filled_by": r["filled_by"], "why": "; ".join(r["review_reasons"] or r.get("deferred_reasons", [])),
                           "notes": "; ".join(r["notes"]), "text": r["text"][:160]})
        n_rev = sum(r["needs_review"] for r in rows)
        n_in = sum(r["in_scope"] for r in rows)
        n_in_rev = sum(r["needs_review"] and r["in_scope"] for r in rows)
        print(f"{rid:42} {len(rows):4} criteria, {n_in:3} RA/asthma, review: {n_in_rev:3} RA/asthma, {n_rev:4} total")
    with open(os.path.join(a.out, "review_report.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(report[0]))
        w.writeheader()
        w.writerows(report)
    tot = len(report)
    ins = [r for r in report if r["in_scope"]]
    print(f"\n{tot} criteria sorted. {len(ins)} are in RA/asthma criteria our patients use; "
          f"{sum(r['needs_review'] for r in ins)} of those still need review. Report: normalized/review_report.csv")


if __name__ == "__main__":
    main()