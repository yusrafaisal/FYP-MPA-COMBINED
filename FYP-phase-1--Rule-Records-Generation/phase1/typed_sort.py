"""TYPED SORTER: turns a rule record written under the typed contract (record["contract"] == "typed/v1") into a
`sorted_rule_record/v1`, the same file format Sakina's sorter writes, so the matcher and the UI need no change.

How it stays separate from Sakina's sorter: this file never edits hers. It is HANDED her loaded module (`sc`) and vocabulary (`V`)
and reuses only her read-only helpers (the drug / disease / lab / specialty look-ups in vocab.json, make_leaf, apply_fix, auto_split,
the WAIVER pattern). What differs from her sorter is ONE rule: a number or yes/no the contract defines is read from its field,
never searched for in the sentence. A field that is absent means "the policy states no such limit".

Records without the marker keep going through her sorter (backend/app/services/sorting.py decides).
Plain code, free to run. No model call."""
from __future__ import annotations

import re

from phase1 import contract

MONTH, WEEK = 30, 7   # same constants as Sakina's duration_days, so a typed "3 months" equals her "3 months"

DOSE_FLAG = ("the policy words a dose level ('high-dose' / 'maximum') but there is no dose rule for {drugs}, so the dose cannot be checked: manual review")
HUMAN_FLAG = "the policy words something no number can check ({what}): manual review"
# A value the matcher takes from vocab.json (a cited source) instead of from the policy is shown to the reviewer as ONE item they approve if the source is fine.
# It starts with this text; the backend shows an unknown reason as written, so no backend change is needed.
CONFIRM = "Confirm a value from a source, not from the policy: "
NO_SOURCE = "no source is recorded for this value in vocab.json -> source_notes"
RESPONSE_NAMED = re.compile(r"fev1|rescue|exacerbation", re.I)   # words in a sentence that name the measure itself (mirrors RESPONSE_WORDS in sort_criteria.py)
CITED = re.compile(r"\b(19|20)\d{2}\b")   # a published source names a year (Schatz 2009); an internal script does not


def cited_rule(rule):
    """A vocab response rule may be used only when its 'why' cites a publication, never an internal script."""
    why = str((rule or {}).get("why") or "")
    return bool(CITED.search(why)) and ".py" not in why


LAB_NOW = {"before_request": "baseline_before_as_of", "current": "latest_before_as_of"}


def ics_source_tag(text: str) -> str:
    """The vocab source note the MATCHER will quote for an inhaled-steroid dose level. Mirrors matcher/checks.py _ics_threshold (a test compares them)."""
    t = (text or "").lower()
    if re.search(r"fluticasone\s*>\s*(\d+)\s*mcg", t):
        return "ICS_POLICY_NUMBER"
    if "medium- or high-dose" in t or "medium or high" in t:
        return "ICS_MEDIUM"
    return "ICS_MAX_STRENGTH" if "maximally" in t else "ICS_HIGH"


def _confirm(V, tag: str, what: str) -> str:
    note = (V.v.get("source_notes") or {}).get(tag)
    return CONFIRM + (note if note else f"{what}; {NO_SOURCE} ({tag})")


def _p(criterion: dict) -> dict:
    return {k: v for k, v in (criterion.get("parameters") or {}).items() if not contract._blank(v)}


def _days(months) -> int | None:
    return None if months in (None, "") else int(round(float(months) * MONTH))


def _lookback(months) -> int | None:
    if months in (None, ""):
        return None
    return _days(months) + (5 if float(months) == 12 else 0)   # her convention: 12 months = 365 days


def legacy_view(criterion: dict) -> dict:
    """The criterion as Sakina's handlers expect to read it: ONLY names of drugs / specialties / measures are passed on (her handlers
    look these up in vocab.json). Every number and flag is set by this file afterwards, so none of them is read from the sentence's text twice."""
    t, p = criterion.get("criterion_type"), _p(criterion)
    lp: dict = {}
    if t in ("step_therapy", "prior_biologic_exposure", "currently_on_drug", "required_concomitant_therapy"):
        lp["drugs"] = list(p.get("drugs_any_of") or []) + list(p.get("classes") or []) + [d for reg in p.get("regimens") or [] for d in reg]
    elif t == "combination_exclusion":
        lp["excluded"] = list(p.get("excluded_drugs") or []) + list(p.get("excluded_classes") or [])
        lp["allowed_concurrent"] = list(p.get("allowed_drugs") or [])
    elif t == "prescriber_specialty":
        lp["accepted_specialties"] = list(p.get("accepted_specialties") or [])
    elif t == "positive_clinical_response":
        lp["accepted_measures"] = list(p.get("measures") or [])
    elif t == "screening_or_lab":
        if re.search(r"\big[ -]?e\b|immunoglobulin e", str(p.get("lab_test") or ""), re.I):   # her IgE reader takes the numbers ONLY for an IgE test: any other test is read from the sentence as before
            if p.get("value_min") is not None:
                lp["min_ige_iu_ml"] = p["value_min"]
            if p.get("value_max") is not None:
                lp["max_ige_iu_ml"] = p["value_max"]
    elif t == "dosing_per_fda_label":
        if p.get("max_dose_mg") is not None:
            lp["max_dose_mg"] = p["max_dose_mg"]
    elif t == "diagnosis":
        lp["severity_qualifier"] = p.get("severity_wording") or ""
    desc = criterion.get("description") or ""
    if t == "event_count" and p.get("event"):
        desc = f"{desc} [{p['event']}]"       # her event reader recognises steroid / emergency / inpatient / urgent care words
    return {"description": desc, "parameters": lp, "criterion_type": "other" if t == "event_count" else t,
            "criterion_id": criterion.get("criterion_id")}


def _apply_fields(check: str, criterion: dict, params: dict, V, notes: list, review: list) -> dict:
    """Override what the contract defines with the typed value. Absent field = no such limit."""
    t, p = criterion.get("criterion_type"), _p(criterion)
    excused = bool(p.get("excused_by"))
    if check == "prior_therapy":
        drugs = params.get("drugs") or []
        params["min_days"] = _days(p.get("min_duration_months"))
        params["min_count"] = int(p.get("min_count") or 1)
        params["lookback_days"] = _lookback(p.get("lookback_months"))
        params["intolerance_counts"] = excused
        maximum, high = bool(p.get("at_max_dose")), bool(p.get("high_dose"))
        params["at_max_dose"] = maximum or high      # the matcher's one dose switch; WHICH level it means is decided below and shown to the reviewer
        params.pop("wording_flags", None)
        review[:] = [r for r in review if not r.startswith("the policy words a dose level")]   # her handler's own dose flag: replaced by the per-drug one below
        ics = set(V.classes.get("ICS", []))
        if params["at_max_dose"] and drugs and ics.intersection(drugs):
            # the dose belongs to the steroid, which has its own dose table in vocab.json (not stated in the policy): the reviewer confirms the source
            review.append(_confirm(V, ics_source_tag(criterion.get("description")), "the inhaled-steroid dose level"))
        elif params["at_max_dose"] and drugs:
            # "high-dose" has no meaning for a drug without a stated number: always a person. "maximum" uses the matcher's per-drug maximum when it has one.
            lacking = list(drugs) if high and not maximum else [d for d in drugs if not V.drugs.get(d, {}).get("max_dose_mg_week")]
            if lacking:   # per drug (Sakina's version skips the whole list when ONE drug has a dose rule)
                why = DOSE_FLAG.format(drugs=", ".join(lacking))
                params["wording_flags"] = [why]
                review.append(why)
            for d in drugs:
                mx = V.drugs.get(d, {}).get("max_dose_mg_week")
                if maximum and mx:
                    review.append(_confirm(V, f"MAXDOSE_{d.upper()}", f"'maximum dose' of {d} was read as {mx} mg/week"))
    elif check == "current_therapy":
        params["min_days"] = _days(p.get("min_duration_months"))
        params["waiver_if_intolerant"] = excused
        if p.get("timing") == "before_request":
            params["before_request_only"] = True
        # timing "current" never switches it OFF: for the requested drug itself Sakina's reading stays (only orders dated BEFORE the request count,
        # because the request itself would otherwise prove "currently on <this drug>" for a first-time patient and satisfy the whole ANY group)
    elif check == "age":
        if p.get("age_years_min") is not None:
            params.update(op="gt" if p.get("exclusive") else "gte", value=p["age_years_min"], unit="years")
        elif p.get("age_years_max") is not None:
            params.update(op="lt" if p.get("exclusive") else "lte", value=p["age_years_max"], unit="years")
        else:
            params.update(op=None, value=None, unit="years")
            review.append("age number not found")
    elif check == "lab_threshold" and params is not None:
        for fld, key in (("unit", "unit"), ("min_pct_increase", "min_pct_increase"),
                         ("min_ml_increase", "min_ml_increase"), ("waived_below_age", "ml_rule_waived_below_age")):
            if p.get(fld) is not None:
                params[key] = p[fld]
        if p.get("timing") is not None:   # the matcher knows two timings; the PDF's own word ("pre-treatment") is read as before_request
            t = "before_request" if str(p["timing"]).lower() in contract.LAB_TIMING_ALIASES else p["timing"]
            params["timing"] = LAB_NOW.get(t, params.get("timing"))
        if p.get("upper_limit_stated") is False:
            params["upper_limit_unstated"] = True
    elif check == "event_count":
        params["min_count"] = int(p.get("min_count") or 1)
        params["lookback_days"] = _lookback(p.get("lookback_months"))
        params["min_duration_days"] = p.get("min_duration_days")
        if params["lookback_days"]:   # her handler wrote "no time window" because it read the sentence; the typed window replaces that reading
            notes[:] = [n for n in notes if not n.startswith("no time window in the policy text")]
    elif check == "response":
        named = any(V.measure(m)[0] for m in p.get("measures") or []) or bool(RESPONSE_NAMED.search(str(criterion.get("description") or "")))
        if not named and not p.get("needs_human"):   # her handler fell back to the disease's usual score: that score is not in the policy
            rules = [(m, (V.v["measures"].get(m) or {}).get("response_rule")) for m in params.get("measures") or []]
            rules = [(m, r) for m, r in rules if cited_rule(r)]
            if rules:   # a cited rule exists in vocab.json: use it, and show the reviewer exactly what was used and where it comes from
                for m, r in rules:
                    review.append(f"{CONFIRM}the policy names no score for a good response, so it was read as {m}: {r.get('needs')}. Source: {r.get('why')}.")
            else:       # nothing to use: a person decides
                why = HUMAN_FLAG.format(what="the policy names no score for a good response")
                params["wording_flags"] = list(params.get("wording_flags") or []) + [why]
                review.append(why)
    elif check == "diagnosis" and p.get("min_duration_months") is not None:
        params["min_duration_days"] = _days(p["min_duration_months"])
    if p.get("needs_human"):
        why = HUMAN_FLAG.format(what=str(p["needs_human"]).strip().rstrip("."))
        params["wording_flags"] = list(params.get("wording_flags") or []) + [why]
        review.append(why)
        if check == "response" and params.get("wording_flags"):
            notes[:] = [n for n in notes if "used the disease's usual score" not in n]
    return params


def sort_leaf_typed(node: dict, ctx: dict, V, sc):
    notes, review = [], []
    view = legacy_view(node)
    if node.get("criterion_type") == "event_count":
        check, why = "event_count", None
    else:
        check, why = sc.choose_check(view, ctx, V)
    if why:
        notes.append(f"check type changed from {node.get('criterion_type')}: {why}")
    params = sc.HANDLERS[check](view, ctx, V, notes, review)
    if not node.get("copied_from"):   # a criterion the backend copied in from the record's exclusions has no fields by design
        for _kind, msg in contract.problems(node):   # the verifier stops these before a record is saved; this catches a record stamped typed by hand
            review.append("the record's fields do not follow the typed contract: " + msg)
    if params is None:   # her lab reader gave up
        if check == "lab_threshold" and re.search(r"skin|prick", sc.low(view["description"])):
            check, params = "procedure", sc.p_procedure(view, ctx, V, notes, review)
        else:
            check, params = "other", {}
            notes.append("lab/test not recognised; treated as not in the chart")
    if contract.TYPES.get(node.get("criterion_type"), {}).get("check") == check:
        params = _apply_fields(check, node, params, V, notes, review)
    else:   # her check choice moved this criterion to a check its type has no fields for (e.g. a labelled attestation that names drugs): her reading stays, said so
        notes.append(f"typed fields not applied: a '{node.get('criterion_type')}' criterion has none for the '{check}' check; read from the sentence as before")
        if (node.get("parameters") or {}).get("needs_human"):
            params = _apply_fields(check, {"criterion_type": None, "parameters": {"needs_human": (node.get("parameters") or {})["needs_human"]}}, params, V, notes, review)
    if (node.get("parameters") or {}).get("effective_from"):
        notes.append(f"policy prefix: {node['parameters']['effective_from']}")
    decided = bool(why) and check == "other" and any(w in why for w in ("synthetic chart records", "not generated in our charts", "not a structured chart item"))
    if check == "other" and not decided:
        review.append("no automatic check: result will be Missing until handled")
    return check, params, notes, review


def walk_typed(node, ctx, V, rows, seen, sc):
    """Same tree walk as Sakina's walk(), calling sort_leaf_typed(). Hand fixes, waiver lines, auto split and select_by behave the same."""
    if node.get("node_type") == "criterion":
        key = f'{ctx["indication"]["indication_id"]}|{ctx["set"].get("tier")}|{ctx["set"].get("therapy_phase")}|{node["criterion_id"]}'
        if key in seen:
            seen[key] += 1
            key = f"{key}#{seen[key]}"
        else:
            seen[key] = 1
        check, params, notes, review = sort_leaf_typed(node, ctx, V, sc)
        leaf = sc.make_leaf(node, key, check, params, notes, review, ctx)
        fix = ctx["fixes"].get(key) or ctx["fixes"].get(node["criterion_id"])
        if fix:
            ctx["used_fixes"].add(key if key in ctx["fixes"] else node["criterion_id"])
            out, leaves = sc.apply_fix(leaf, fix)
            rows.extend(leaves)
            return out
        if re.search(sc.WAIVER, sc.low(node["description"])):
            leaf.update(check="other", params={}, applies_when={"never": True}, needs_review=False, review_reasons=[], filled_by="script")
            leaf["notes"].append("waiver, not a requirement: shown as Not Applicable")
        else:
            split = sc.auto_split(leaf, ctx, V) if ctx["in_scope"] else None
            if split:
                rows.extend(split[1])
                return split[0]
        rows.append(leaf)
        return leaf
    if node.get("node_type") == "select_by":
        branches = [(name, b) for name, b in (node.get("branches") or {}).items() if isinstance(b, dict)]
        return {"node_type": "group", "operator": "ANY",
                "label": f"{' or '.join(n.replace('_', ' ') for n, _ in branches)} requirements, by request type",
                "children": [walk_typed(b, ctx, V, rows, seen, sc) for _, b in branches]}
    return {"node_type": "group", "operator": node.get("operator", "ALL"), "label": node.get("label"),
            "children": [walk_typed(c, ctx, V, rows, seen, sc) for c in node.get("children") or []]}


def sort_record_typed(rec: dict, rid: str, source_file: str, sc, V, fixes: dict) -> tuple[dict, list[dict]]:
    """One typed rule record in -> (sorted record, rows) out. `sc` = Sakina's loaded sort_criteria module, `V` = her Vocab, `fixes` = manual_fixes.json."""
    svc = rec.get("service", {})
    requested = V.ingredient(svc.get("generic_name", "")) or V.ingredient(svc.get("drug_name", ""))
    rows, inds, used = [], [], set()
    rec_fixes = {k: v for k, v in (fixes.get(rid) or {}).items() if not k.startswith("_")}
    for ind in rec.get("indications", []):
        disease = V.disease_of(ind.get("indication_name"))
        has_mn = any(s.get("tier") == "medically_necessary" for s in ind.get("criteria_sets", []))
        sets = []
        for s in ind.get("criteria_sets", []):
            in_scope = disease in ("ra", "asthma") and (s.get("tier") == "medically_necessary" or not has_mn)
            ctx = {"indication": ind, "set": s, "disease": disease, "requested_drug": requested,
                   "in_scope": in_scope, "fixes": rec_fixes, "used_fixes": used}
            sets.append({"tier": s.get("tier"), "therapy_phase": s.get("therapy_phase"), "in_scope": in_scope,
                         "root": walk_typed(s["root"], ctx, V, rows, {}, sc)})
        inds.append({"indication_id": ind.get("indication_id"), "indication_name": ind.get("indication_name"),
                     "disease": disease, "icd10_codes": [(c.get("code") if isinstance(c, dict) else str(c)) for c in ind.get("icd10_codes") or []],
                     "criteria_sets": sets})
    out = {"format": "sorted_rule_record/v1", "record_id": rid, "record_id_inside_file": rec.get("record_id"),
           "source_file": source_file, "drug": svc.get("drug_name"), "requested_ingredient": requested,
           "payer": rec.get("payer", {}).get("payer_name"), "status": rec.get("status"), "indications": inds}
    return out, rows


# ---- the converter used by the shadow test and by tests: old-style parameters -> typed fields --------------------------
_DRUG_KEYS = ("required_agents_any_of", "required_agents", "agents_any_of", "agent_classes_any_of", "agent_class", "agent_examples", "therapy_class",
              "required_dose_levels_any_of", "required_drugs", "drugs", "accepted_drugs", "drug_names", "agents", "required_classes", "accepted_classes",
              "drug", "current_medication", "excluded_drugs", "excluded", "excluded_classes")


def _names(v) -> list[str]:
    if v in (None, "", [], {}):
        return []
    if isinstance(v, str):
        return [v]
    out = []
    for x in v if isinstance(v, list) else [v]:
        out += _names(x) if isinstance(x, (list, str)) else []
    return out


def to_typed(criterion: dict, from_sentence: bool = False) -> dict:
    """Best-effort conversion of ONE old-style criterion (the keys the old prompt asked for) into typed fields. NEVER used to sort a record:
    only to (a) show the model reference examples in the typed format (examples.py) and (b) compare the two sorters on the existing records.
    With from_sentence=False it reads only the old keys, so a difference found by a comparison is a number the old sorter took from the sentence.
    With from_sentence=True it also writes what the sentence states (length of use, 'unless contraindicated', maximum dose), as a model that
    follows the contract would."""
    t, p = criterion.get("criterion_type"), criterion.get("parameters") or {}
    out: dict = {}

    def first(*keys):
        for k in keys:
            if p.get(k) not in (None, "", [], {}):
                return p[k]
        return None
    if t in ("step_therapy", "prior_biologic_exposure", "currently_on_drug", "required_concomitant_therapy"):
        regs = first("required_regimens", "regimens")
        if regs and isinstance(regs, list):
            out["regimens"] = [r if isinstance(r, list) else [r] for r in regs]
        names = []
        for k in _DRUG_KEYS:
            names += _names(p.get(k))
        if names:
            out["drugs_any_of"] = list(dict.fromkeys(names))
        m = first("min_trial_months", "min_consecutive_months", "min_months", "min_therapy_duration_months", "min_months_on_therapy", "min_prior_therapy_months")
        w, d = first("min_trial_weeks"), first("min_trial_days")
        if m is not None:
            out["min_duration_months"] = m
        elif w is not None:
            out["min_duration_months"] = round(float(w) * 7 / MONTH, 2)
        elif d is not None:
            out["min_duration_months"] = round(float(d) / MONTH, 2)
        if p.get("at_max_dose_required"):
            out["at_max_dose"] = True
        c = first("min_count", "required_count", "required_prior_agents_count", "min_agents_tried", "min_classes_failed", "min_agents_required")
        if isinstance(c, int) and c > 1:
            out["min_count"] = c
        lb = first("lookback_months")
        if lb is not None:
            out["lookback_months"] = lb
        ex = []
        if p.get("contraindication_excuses_trial") or p.get("waiver_if_contraindicated_or_intolerant"):
            ex.append("contraindication")
        if p.get("intolerance_qualifies") or p.get("waiver_if_contraindicated_or_intolerant"):
            ex.append("intolerance")
        if p.get("adverse_effects_excuse_trial"):
            ex.append("adverse_effect")
        if ex:
            out["excused_by"] = ex
    elif t == "combination_exclusion":
        names = _names(first("excluded_drugs", "excluded", "drugs"))
        if names:
            out["excluded_drugs"] = names
        cl = _names(first("excluded_classes"))
        if cl:
            out["excluded_classes"] = cl
        al = first("allowed_concurrent")
        if al:
            out["allowed_drugs"] = list(al)
    elif t == "prescriber_specialty":
        if first("accepted_specialties"):
            out["accepted_specialties"] = list(p["accepted_specialties"])
    elif t == "age_requirement":
        v = first("age_years_min", "min_age", "minimum_age", "min_age_years")
        if v is not None:
            out["age_years_min"] = v
        elif first("age_years_max") is not None:
            out["age_years_max"] = p["age_years_max"]
        elif p.get("operator") and p.get("value") is not None:
            out["age_years_max" if p["operator"] in ("lt", "lte") else "age_years_min"] = p["value"]
            if p["operator"] in ("gt", "lt"):
                out["exclusive"] = True
    elif t == "positive_clinical_response":
        if first("accepted_measures", "measures"):
            out["measures"] = list(first("accepted_measures", "measures"))
    elif t == "screening_or_lab":
        v = first("min_ige_iu_ml", "min_IgE_level")
        if v is not None:
            out["value_min"] = v
            out["lab_test"] = "IgE"
        if first("max_ige_iu_ml") is not None:
            out["value_max"] = p["max_ige_iu_ml"]
        if first("fev1_percent_predicted_max_exclusive") is not None:
            out.update(lab_test="FEV1 percent predicted", value_max=p["fev1_percent_predicted_max_exclusive"])
        if first("fev1_fvc_ratio_max_exclusive") is not None:
            out.update(lab_test="FEV1/FVC ratio", value_max=p["fev1_fvc_ratio_max_exclusive"])
        if first("fev1_increase_percent_min") is not None:
            out.update(lab_test="FEV1 bronchodilator response", min_pct_increase=p["fev1_increase_percent_min"])
            if first("fev1_increase_ml_min") is not None:
                out["min_ml_increase"] = p["fev1_increase_ml_min"]
            if p.get("age_6_to_11_ml_requirement_waived"):
                out["waived_below_age"] = 12
        if first("unit") and "lab_test" in out:
            out["unit"] = p["unit"]
        if first("min_bsa_percent") is not None:
            out.update(lab_test="body surface area involved (percent)", value_min=p["min_bsa_percent"])
    elif t == "procedure_requirement":
        pr = first("procedure")
        if pr:
            out["procedure"] = str(pr)
    elif t == "dosing_per_fda_label":
        for k in ("max_dose_mg", "max_dose_mg_per_kg", "max_dose_mg_per_m2", "dose_min_mg", "frequency", "route", "bands", "options", "dose_determination"):
            if first(k) is not None:
                out[k] = p[k]
    for k in ("examples", "effective_from"):
        if first(k) is not None:
            out[k] = p[k]
    if p.get("agent_list_is_exhaustive") is True or p.get("excluded_classes_are_examples") is False:
        out["list_is_closed"] = True
    if from_sentence:
        d = criterion.get("description") or ""
        trial = [m for m in contract._LENGTH.finditer(d) if m.group(2).lower() in ("day", "week", "month")
                 and not contract._LOOKBACK_CONTEXT.search(d[:m.start()].rstrip()[-20:] + " ")]
        if t in contract._LENGTH_FIELDS and trial and "min_duration_months" not in out:
            v = round(contract._days(trial[0].group(1), trial[0].group(2)) / MONTH, 2)
            out["min_duration_months"] = int(v) if v == int(v) else v
        if t in ("step_therapy", "prior_biologic_exposure") and re.search(r"(previous|past|prior|last)\s+(year|12 months)|within the past 12 months", d.lower()):
            out.setdefault("lookback_months", 12)
        if t in ("step_therapy", "currently_on_drug", "required_concomitant_therapy") and contract._EXCEPTION.search(d):
            out.setdefault("excused_by", ["contraindication"])
        if t == "step_therapy" and contract._MAX_WORD.search(d):
            out.setdefault("at_max_dose", True)
        elif t == "step_therapy" and contract._HIGH_WORD.search(d):
            out.setdefault("high_dose", True)
    return out
