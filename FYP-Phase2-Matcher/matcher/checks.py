"""The 13 check types. Each takes (params, chart, ctx) and returns a Result.

ctx holds: vocab, as_of (date the chart is judged on), start (date of the drug request being
evaluated), request (that request's chart item), phase ("initial"/"continuation").
Result labels and reason codes follow SDS 4.3 and contracts/evaluation_format.md.
"""
import re
from datetime import date

MET, NOT_MET, MISSING, UNCLEAR, NA = "Met", "Not Met", "Missing", "Unclear", "Not Applicable"


def R(result, code, text, evidence=None, notes=None):
    """notes = short source notes for the reviewer (where a value came from). They never change the result."""
    return {"result": result, "reason_code": code, "reason_text": text, "evidence": evidence or [], "notes": notes or []}


def N(ctx, *tags):
    """Look up source notes by tag in vocab.json -> source_notes."""
    sn = ctx["vocab"].v.get("source_notes", {})
    return [sn[t] for t in tags if t in sn]


def leaf_text(ctx):
    return (ctx.get("leaf_text") or "").lower()


def D(s):
    return date.fromisoformat(s) if s else None


def days(a, b):
    """Days from a to b (b - a)."""
    return (D(b) - D(a)).days


def ev(item, value=None, unit=None, display=None):
    ref = item.get("ref", {})
    return {"resource_type": ref.get("resource_type"), "resource_id": ref.get("resource_id"), "path": ref.get("path"),
            "date": item.get("date") or item.get("onset"), "display": display or item.get("display") or
            ", ".join(c.get("display", "") for c in item.get("codes", [])[:2]),
            "value": item.get("value", item.get("dose_value")) if value is None else value,
            "unit": item.get("unit", item.get("dose_unit")) if unit is None else unit}


def compare(v, op, target):
    return {"gt": v > target, "gte": v >= target, "lt": v < target, "lte": v <= target, "eq": v == target}[op]


def age_on(chart, day):
    b = D(chart["patient"].get("birth_date"))
    d = D(day)
    if not b:
        return None
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


# ------------------------------------------------------------------ chart helpers
def orders(chart, ctx, upto=None, include_request=False):
    """Medication orders (not per-dose copies) dated on/before `upto` (default as_of)."""
    upto = upto or ctx["as_of"]
    req = ctx.get("request") or {}
    out = []
    for m in chart["medications"]:
        if m["kind"] != "request" or m.get("is_dose_record") or not m.get("date") or m["date"] > upto:
            continue
        if not include_request and req and m["ref"]["resource_id"] == req.get("ref", {}).get("resource_id"):
            continue
        out.append(m)
    return out


def doses(chart, matcher):
    """Clinic doses (MedicationAdministration) matching a drug."""
    return [m for m in chart["medications"] if m["kind"] == "administration" and matcher(m)]


def latest_obs(chart, loincs, upto, after=None):
    items = [o for o in chart["observations"] if o["loinc"] in loincs and o["date"] and o["date"] <= upto
             and (after is None or o["date"] > after)]
    if not items:
        return None, []
    last = max(o["date"] for o in items)
    same = [o for o in items if o["date"] == last]
    return same[-1], same


# ------------------------------------------------------------------ 1 diagnosis
def check_diagnosis(p, chart, ctx):
    pref, snomed = p.get("icd10_prefixes") or [], set(p.get("snomed") or [])
    hits = [c for c in chart["conditions"] if (c.get("onset") or "") <= ctx["as_of"] and any(
        (x["code"] or "").startswith(tuple(pref)) or x["code"] in snomed for x in c["codes"])]
    if not hits:
        return R(NOT_MET if chart["conditions"] else MISSING, "VALUE_FAILS" if chart["conditions"] else "NO_DATA",
                 "diagnosis not found on the problem list")
    evid = [ev(hits[-1])]
    mind = p.get("min_duration_days")           # "diagnosis for at least N months": counted from the earliest start date on the problem list
    if mind:
        longest = max((days(c["onset"], ctx["as_of"]) for c in hits if c.get("onset")), default=None)
        if longest is None:
            return R(UNCLEAR, "INSUFFICIENT_DETAIL", "the diagnosis has no start date, so how long it has lasted cannot be checked: manual review", evid)
        if longest < mind:
            return R(NOT_MET, "VALUE_FAILS", f"diagnosis on the problem list for {longest} days; the policy needs {mind}", evid)
    sev = p.get("severity_rule")
    if not sev:
        return R(MET, "VALUE_OK", "diagnosis on the problem list", evid)
    if sev["type"] == "icd10":
        ok = [c for c in hits if any((x["code"] or "").startswith(tuple(sev["icd10_prefixes"])) for x in c["codes"])]
        if ok:
            return R(MET, "VALUE_OK", "diagnosis coded at the required severity", [ev(ok[-1])], N(ctx, "ICD_SEVERITY"))
        return R(NOT_MET, "VALUE_FAILS", "diagnosis present but not coded as " + "/".join(sev["icd10_prefixes"]), evid, N(ctx, "ICD_SEVERITY"))
    # lab-based severity, e.g. CDAI > 10
    if ctx.get("phase") == "continuation":
        # The Humana RA policy has one list of criteria and no separate renewal criteria, and it does not say when disease
        # activity is measured at a renewal. After treatment the score normally falls, so the latest score would fail responders.
        return R(UNCLEAR, "INSUFFICIENT_DETAIL", f"the policy does not say when {sev['measure']} activity is measured at a renewal: manual review",
                 evid, N(ctx, "RENEWAL_SEVERITY"))
    loincs = ctx["vocab"].loinc(sev["measure"])
    last, same = latest_obs(chart, loincs, ctx["as_of"])
    if not last:
        return R(MISSING, "NO_DATA", f"diagnosis found but no {sev['measure']} score to show severity", evid)
    if len({o["value"] for o in same}) > 1:
        return R(UNCLEAR, "CONFLICTING_DATA", f"two different {sev['measure']} values on {last['date']}", evid + [ev(o) for o in same])
    ok = compare(last["value"], sev["op"], sev["value"])
    return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
             f"latest {sev['measure']} before the request is {last['value']:g} (needs {sev['op']} {sev['value']})", evid + [ev(last)])


# ------------------------------------------------------------------ 2 age
def check_age(p, chart, ctx):
    a = age_on(chart, ctx["as_of"])
    if a is None or p.get("value") is None:
        return R(MISSING, "NO_DATA", "birth date missing")
    ok = compare(a, p.get("op") or "gte", p["value"])
    item = {"ref": {"resource_type": "Patient", "resource_id": chart["patient"].get("id"), "path": "birthDate"},
            "date": chart["patient"].get("birth_date")}
    return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
             f"age {a} on {ctx['as_of']} (needs {p.get('op')} {p['value']})", [ev(item, a, "years", "age")])


# ------------------------------------------------------------------ 3 prescriber specialty
def check_specialty(p, chart, ctx):
    req = ctx.get("request") or {}
    if not chart.get("practitioners"):
        return R(MISSING, "NO_DATA", "no practitioner file loaded, so the prescriber's specialty is unknown")
    codes = chart["practitioners"].get(req.get("requester"))
    if codes is None:
        return R(MISSING, "NO_DATA", "prescriber not found in the practitioner file")
    item = {"ref": {"resource_type": "PractitionerRole", "resource_id": req.get("requester"), "path": "specialty"}}
    ok = bool(set(codes) & set(p.get("nucc") or []))
    if not ok and "in consultation with" in leaf_text(ctx):
        return R(UNCLEAR, "INSUFFICIENT_DETAIL",
                 f"prescriber specialty {'/'.join(codes) or 'none'} is not on the list, but the policy also accepts "
                 "'in consultation with' one and the chart cannot show a consultation: manual review",
                 [ev(item, "/".join(codes), None, "prescriber specialty")], N(ctx, "CONSULT"))
    return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
             f"prescriber specialty {'/'.join(codes) or 'none'}; accepted: {', '.join(p.get('specialties') or [])}",
             [ev(item, "/".join(codes), None, "prescriber specialty")])


# ------------------------------------------------------------------ 4 prior therapy
def _ics_threshold(ctx):
    """(mcg of fluticasone per day that a dose must EXCEED, note tag). A number written in the policy text wins."""
    t = leaf_text(ctx)
    m = re.search(r"fluticasone\s*>\s*(\d+)\s*mcg", t)
    d = ctx["vocab"].v["ics_dose"]
    if m:
        return int(m.group(1)), "ICS_POLICY_NUMBER"
    if "medium- or high-dose" in t or "medium or high" in t:
        return d["medium_above_mcg_per_day"], "ICS_MEDIUM"
    return d["high_above_mcg_per_day"], ("ICS_MAX_STRENGTH" if "maximally" in t else "ICS_HIGH")


def _prior_dose_gated(p, chart, ctx):
    """'High-dose', 'maximally dosed', 'medium- or high-dose' inhaled steroid.
    A product counts only if its fluticasone-equivalent dose is in vocab.json -> ics_dose and is above the threshold.
    A product we have no dose for is Unclear (manual review): it is never guessed."""
    V = ctx["vocab"]
    table, ics, ics_laba = V.v["ics_dose"]["products"], set(V.v["classes"]["ICS"]), set(V.v["classes"]["ICS_LABA"])
    thr, tag = _ics_threshold(ctx)
    need = p.get("min_days") or 0
    partner = bool({"LABA", "LTRA", "asthma_controllers"} & set(p.get("drug_classes") or []))
    meds = orders(chart, ctx, upto=ctx["start"])
    notes = N(ctx, tag) + (N(ctx, "MONTH_DAYS") if need else [])
    if re.search(r"controlled|adequate control", leaf_text(ctx)):
        act, _ = latest_obs(chart, V.loinc("ACT"), ctx["start"])
        notes += N(ctx, "CONTROL_NOT_TESTED") + ([f"Latest ACT before the request: {act['value']:g} on {act['date']}."] if act else ["No ACT score before the request."])
    good, low, unknown, evid = [], [], [], []
    for ing in p.get("drugs") or []:
        if ing not in ics:
            continue
        mine = [m for m in meds if V.med_matches(m, ing)]
        for m in mine:
            mcg = next((t[m.get("rxnorm")]["fluticasone_mcg_per_day"] for t in table.values() if m.get("rxnorm") in t), None)
            (unknown if mcg is None else good if mcg > thr else low).append((ing, m, mcg))
    ok = [(i, m, c) for i, m, c in good if days(m["date"], ctx["start"]) >= need]
    # an ICS that is not a combination inhaler needs a LABA/LTRA partner when the policy asks for one
    partner_ok = True
    if ok and partner and not any(i in ics_laba for i, _, _ in ok):
        pd = [m for m in meds for ing in p.get("drugs") or [] if ing not in ics and V.med_matches(m, ing)]
        partner_ok = any(days(m["date"], ctx["start"]) >= need for m in pd)
    if ok and partner_ok:
        first = min(ok, key=lambda x: x[1]["date"])
        return R(MET, "VALUE_OK", f"{first[1]['display']} (about {first[2]} mcg fluticasone/day) since {first[1]['date']}, "
                 f"{days(first[1]['date'], ctx['start'])} days before the request; needs above {thr} mcg/day for {need} days",
                 [ev(first[1], days(first[1]["date"], ctx["start"]), "days before request")], notes)
    if ok and not partner_ok:
        return R(NOT_MET, "VALUE_FAILS", "high-dose steroid found but no LABA/LTRA taken alongside it long enough", [ev(ok[0][1])], notes)
    if unknown and not good:
        i, m, _ = unknown[0]
        return R(UNCLEAR, "INSUFFICIENT_DETAIL", f"{m['display']}: we have no dose table for this product, so high/medium/low cannot be read: manual review",
                 [ev(m)], notes)
    if good:   # right dose but not long enough
        i, m, c = min(good, key=lambda x: x[1]["date"])
        return R(NOT_MET, "VALUE_FAILS", f"{m['display']} only {days(m['date'], ctx['start'])} days before the request; needs {need}", [ev(m)], notes)
    if low:
        i, m, c = low[-1]
        return R(NOT_MET, "VALUE_FAILS", f"{m['display']} is about {c} mcg fluticasone/day; policy needs above {thr}", [ev(m)], notes)
    if not chart["medications"]:
        return R(MISSING, "NO_DATA", "no medication history in the chart")
    return R(NOT_MET, "VALUE_FAILS", "no inhaled steroid found before the request", [], notes)


def check_prior(p, chart, ctx):
    V = ctx["vocab"]
    t = leaf_text(ctx)
    has_ics = any(i in V.v["classes"]["ICS"] for i in p.get("drugs") or [])      # RA records never take this path
    if has_ics and ((p.get("at_max_dose") and not any(V.max_dose_mg_week(i) for i in p.get("drugs") or []))
                    or "medium- or high-dose" in t):
        return _prior_dose_gated(p, chart, ctx)
    drugs, products = p.get("drugs") or [], p.get("products")
    win_start = None
    if p.get("lookback_days"):
        win_start = date.fromordinal(D(ctx["as_of"]).toordinal() - p["lookback_days"]).isoformat()
    meds = [m for m in orders(chart, ctx, upto=ctx["start"]) if not win_start or m["date"] >= win_start]
    passed, tried, evid = [], [], []
    for ing in drugs:
        mine = [m for m in meds if V.med_matches(m, ing, products)]
        intolerant = p.get("intolerance_counts") and [a for a in chart["allergies"] if V.allergy_matches(a, ing)]
        if intolerant:
            passed.append(ing)
            evid.append(ev(intolerant[0], "intolerance", None))
            continue
        if not mine:
            continue
        tried.append(ing)
        first = min(m["date"] for m in mine)
        need = p.get("min_days") or 0
        if p.get("at_max_dose") and V.max_dose_mg_week(ing):
            mx = V.max_dose_mg_week(ing)
            at_max = [m for m in mine if (m.get("dose_value") or 0) >= mx]
            if not at_max:
                evid.append(ev(mine[-1]))
                continue
            first = min(m["date"] for m in at_max)
        if days(first, ctx["start"]) >= need:
            passed.append(ing)
            evid.append(ev([m for m in mine if m["date"] == first][0], days(first, ctx["start"]), "days before request"))
        else:
            evid.append(ev(mine[-1], days(first, ctx["start"]), "days before request"))
    need_n = p.get("min_count") or 1
    notes = (N(ctx, "MONTH_DAYS") if p.get("min_days") else [])
    if re.search(r"controlled|adequate control", t):
        act, _ = latest_obs(chart, V.loinc("ACT"), ctx["start"])
        notes += N(ctx, "CONTROL_NOT_TESTED") + ([f"Latest ACT before the request: {act['value']:g} on {act['date']}."] if act else ["No ACT score before the request."])
    if len(passed) >= need_n:
        return R(MET, "VALUE_OK", f"tried {', '.join(passed)}", evid, notes)
    if tried:
        return R(NOT_MET, "VALUE_FAILS", f"tried {', '.join(tried)} but not long enough / not at the required dose / not enough drugs", evid, notes)
    if not chart["medications"]:
        return R(MISSING, "NO_DATA", "no medication history in the chart")
    return R(NOT_MET, "VALUE_FAILS", "none of the required drugs found before the request")


# ------------------------------------------------------------------ 5 current therapy
def check_current(p, chart, ctx):
    V = ctx["vocab"]
    drugs = p.get("drugs") or []
    if p.get("waiver_if_intolerant"):
        for ing in drugs:
            al = [a for a in chart["allergies"] if V.allergy_matches(a, ing)]
            if al:
                return R(MET, "VALUE_OK", f"intolerant to {ing}, so the requirement is waived", [ev(al[0])])
    if p.get("before_request_only"):
        # own drug: orders or doses dated strictly before the request being evaluated
        cutoff = ctx["start"] if ctx["phase"] == "initial" else ctx["as_of"]
        items = [m for m in chart["medications"] if m["date"] and
                 (m["date"] < cutoff if ctx["phase"] == "initial" else m["date"] <= cutoff)
                 and any(V.med_matches(m, ing) for ing in drugs)]
        if ctx["phase"] == "initial":
            items = [m for m in items if m["date"] < ctx["start"]]
        if not items:
            return R(NOT_MET, "VALUE_FAILS", "no earlier orders or doses of this drug before the request")
        if ctx["phase"] == "initial" and "currently on" in leaf_text(ctx):
            # the policy says only "currently on" and never says how recent: not guessed, so manual review
            return R(UNCLEAR, "INSUFFICIENT_DETAIL",
                     "the policy says 'currently on' but does not say how recent that must be; the chart has an earlier order of this drug, "
                     "so whether it counts as 'currently' is for the reviewer",
                     [ev(items[0]), ev(items[-1])])
        first = min(m["date"] for m in items)
        on_days = days(first, ctx["as_of"])
        if p.get("min_days") and on_days < p["min_days"]:
            return R(NOT_MET, "VALUE_FAILS", f"on the drug {on_days} days; needs {p['min_days']}", [ev(items[0])])
        return R(MET, "VALUE_OK", f"on the drug since {first} ({on_days} days)", [ev(items[0]), ev(items[-1])])
    active = [m for m in orders(chart, ctx, include_request=False) if m["status"] == "active"
              and any(V.med_matches(m, ing) for ing in drugs)]
    if active:
        first = min(m["date"] for m in active)
        if p.get("min_days") and days(first, ctx["as_of"]) < p["min_days"]:
            return R(NOT_MET, "VALUE_FAILS", f"on it {days(first, ctx['as_of'])} days; needs {p['min_days']}", [ev(active[0])])
        return R(MET, "VALUE_OK", "an active order on the request date", [ev(m) for m in active[:3]])
    if not chart["medications"]:
        return R(MISSING, "NO_DATA", "no medication history in the chart")
    return R(NOT_MET, "VALUE_FAILS", "no active order for the required drug on the request date")


# ------------------------------------------------------------------ 6 no concurrent drug
def check_no_concurrent(p, chart, ctx):
    V = ctx["vocab"]
    if not chart["medications"]:
        return R(MISSING, "NO_DATA", "no medication list in the chart, so absence can't be confirmed")
    bad = [m for m in orders(chart, ctx) if m["status"] == "active" and any(V.med_matches(m, ing) for ing in p.get("drugs") or [])]
    if bad:
        return R(NOT_MET, "VALUE_FAILS", "still on " + ", ".join(sorted({m["display"] for m in bad})), [ev(m) for m in bad[:3]])
    return R(MET, "ABSENT_CONFIRMED", "medication list checked: none of the excluded drugs active on the request date")


# ------------------------------------------------------------------ 7 lab threshold
def check_lab(p, chart, ctx):
    V = ctx["vocab"]
    meas = p.get("measure")
    upto = ctx["start"] if p.get("timing") == "baseline_before_as_of" else ctx["as_of"]
    if p.get("op") == "bd_reversibility":
        pre_l = p.get("loinc_pre") or V.loinc("FEV1_PRE_BD")
        post_l = p.get("loinc_post") or V.loinc("FEV1_POST_BD")
        pre, _ = latest_obs(chart, pre_l, upto)
        if not pre:
            return R(MISSING, "NO_DATA", "no before/after bronchodilator FEV1 in the chart")
        posts = [o for o in chart["observations"] if o["loinc"] in post_l and o["date"] == pre["date"]]
        if not posts:
            return R(UNCLEAR, "INSUFFICIENT_DETAIL", "pre-bronchodilator FEV1 has no matching post value", [ev(pre)])
        post = posts[-1]
        inc_l, inc_pct = post["value"] - pre["value"], (post["value"] - pre["value"]) / pre["value"] * 100
        a = age_on(chart, pre["date"]) or 99
        need_ml = not (p.get("ml_rule_waived_below_age") and a < p["ml_rule_waived_below_age"])
        ok = inc_pct >= (p.get("min_pct_increase") or 12) and (not need_ml or inc_l * 1000 >= (p.get("min_ml_increase") or 200))
        return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
                 f"FEV1 {pre['value']:g} -> {post['value']:g} L (+{inc_pct:.0f}%, +{inc_l * 1000:.0f} mL)", [ev(pre), ev(post)])
    loincs = p.get("loinc") or V.loinc(meas)
    if meas == "FEV1_FVC" and "lower limit of normal" in leaf_text(ctx):
        return _airflow_limitation(chart, ctx, loincs, upto)
    pos = V.measures.get(meas, {}).get("positive_at_or_above")
    if pos is not None:   # e.g. allergen-specific IgE: any positive result counts
        items = [o for o in chart["observations"] if o["loinc"] in loincs and o["date"] <= upto]
        if not items:
            return R(MISSING, "NO_DATA", f"no {meas} result in the chart")
        hits = [o for o in items if o["value"] >= (p.get("value") or pos)]
        return R(MET if hits else NOT_MET, "VALUE_OK" if hits else "VALUE_FAILS",
                 f"{len(hits)} positive of {len(items)} {meas} results", [ev(o) for o in (hits or items)[:3]], N(ctx, "IGE_CUTOFF"))
    last, same = latest_obs(chart, loincs, upto)
    if not last:
        return R(MISSING, "NO_DATA", f"no {meas} result before {upto}")
    if len({o["value"] for o in same}) > 1:
        return R(UNCLEAR, "CONFLICTING_DATA", f"two different {meas} values on {last['date']}", [ev(o) for o in same])
    if p.get("value") is None:
        return R(UNCLEAR, "INSUFFICIENT_DETAIL", "no threshold in the sorted record", [ev(last)])
    ok = compare(last["value"], p["op"], p["value"]) and (p.get("value_max") is None or last["value"] <= p["value_max"])
    rng = f" and <= {p['value_max']}" if p.get("value_max") is not None else ""
    return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
             f"{meas} {last['value']:g} {last.get('unit') or ''} on {last['date']} (needs {p['op']} {p['value']}{rng})", [ev(last)],
             (N(ctx, "ACT_CONTROL") if meas == "ACT" else []) + (N(ctx, "IGE_UPPER") if p.get("upper_limit_unstated") else []))


def _airflow_limitation(chart, ctx, loincs, upto):
    """UHC: FEV1 < 80% predicted AND FEV1/FVC below the lower limit of normal (see vocab fev1_fvc_bands)."""
    V = ctx["vocab"]
    b = V.v["fev1_fvc_bands"]
    fev, _ = latest_obs(chart, V.loinc("FEV1_PCT"), upto)
    ratio, _ = latest_obs(chart, loincs, upto)
    notes = N(ctx, "FEV1FVC_LLN")
    if not fev or not ratio:
        return R(MISSING, "NO_DATA", "needs both FEV1 % predicted and FEV1/FVC", [], notes)
    evid = [ev(fev), ev(ratio)]
    if fev["value"] >= 80:
        return R(NOT_MET, "VALUE_FAILS", f"FEV1 {fev['value']:g}% predicted is not below 80%", evid, notes)
    r = ratio["value"]
    if r < b["clearly_reduced_below"]:
        return R(MET, "VALUE_OK", f"FEV1 {fev['value']:g}% predicted and FEV1/FVC {r:g}% (clearly reduced)", evid, notes)
    if r >= b["clearly_normal_from"]:
        return R(NOT_MET, "VALUE_FAILS", f"FEV1/FVC {r:g}% is not reduced", evid, notes)
    return R(UNCLEAR, "INSUFFICIENT_DETAIL", f"FEV1/FVC {r:g}% is in the grey zone ({b['clearly_reduced_below']}-{b['clearly_normal_from'] - 1}%); "
             "the lower limit of normal needs age/sex/height: manual review", evid, notes)


# ------------------------------------------------------------------ 8 event count
def check_events(p, chart, ctx):
    V = ctx["vocab"]
    end = ctx["start"]
    beg = date.fromordinal(D(end).toordinal() - p["lookback_days"]).isoformat() if p.get("lookback_days") else "0000-00-00"
    found = []
    for e in p.get("events") or []:
        if e["kind"] == "medication":
            found += [m for m in orders(chart, ctx, upto=end) if beg <= m["date"] <= end and any(V.med_matches(m, d) for d in e["drugs"])]
        else:
            found += [x for x in chart["encounters"] if x["date"] and beg <= x["date"] <= end and V.encounter_matches(x, e["type"])]
    n = len(found)
    win = f" in the {p['lookback_days']} days before the request" if p.get("lookback_days") else " before the request"
    notes = (N(ctx, "EXAC_DEF") if any(e["kind"] == "medication" for e in p.get("events") or []) else []) + \
            (N(ctx, "MONTH_DAYS") if p.get("lookback_days") else [])
    mind, need_n = p.get("min_duration_days"), p.get("min_count") or 1
    if mind and any(e["kind"] == "medication" for e in p.get("events") or []):
        known = [m for m in found if m.get("course_days") is not None and m["course_days"] >= mind]
        unknown = [m for m in found if m.get("course_days") is None]
        if len(known) < need_n <= len(known) + len(unknown):
            return R(UNCLEAR, "INSUFFICIENT_DETAIL", f"{len(known)} course(s) of at least {mind} days and {len(unknown)} with no length recorded{win}; "
                     f"needs {need_n}: manual review", [ev(x) for x in (known + unknown)[:5]], notes + N(ctx, "BURST_DAYS"))
        found, n = known, len(known)
    ok = n >= need_n
    if not ok and not chart["encounters"] and not chart["medications"]:
        return R(MISSING, "NO_DATA", "no visits or medications in the chart")
    return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
             f"{n} qualifying event(s){win}; needs {p.get('min_count') or 1}", [ev(x) for x in found[:5]], notes)


# ------------------------------------------------------------------ 9 procedure
def check_procedure(p, chart, ctx):
    hits = [x for x in chart["procedures"] if x["snomed"] in (p.get("snomed") or []) and x["date"] and x["date"] <= ctx["start"]]
    if hits and p.get("procedure") == "SKIN_PRICK_TEST" and not ctx["vocab"].v["skin_test_result_recorded"]["value"]:
        return R(UNCLEAR, "INSUFFICIENT_DETAIL", f"skin test done on {hits[-1]['date']} but no result (wheal size) is recorded: manual review",
                 [ev(hits[-1])], N(ctx, "SKIN_TEST"))
    if hits:
        return R(MET, "VALUE_OK", f"{hits[-1]['display']} on {hits[-1]['date']}", [ev(hits[-1])],
                 N(ctx, "SKIN_TEST") if p.get("procedure") == "SKIN_PRICK_TEST" else [])
    return R(MISSING, "NO_DATA", f"no {p.get('procedure')} recorded before the request")


# ------------------------------------------------------------------ 10 dosing
def _gaps(ds):
    return [days(a, b) for a, b in zip(ds, ds[1:])]


def check_dosing(p, chart, ctx):
    V = ctx["vocab"]
    req = ctx.get("request")
    if not req or req.get("dose_value") is None:
        return R(MISSING, "NO_DATA", "the request has no dose")
    dose, period = req["dose_value"], req.get("period_days")
    evid = [ev(req, dose, req.get("dose_unit"))]
    rule = p.get("rule")
    adm = sorted(m["date"] for m in doses(chart, lambda m: V.med_matches(m, p.get("drug"))) if m["date"] and m["date"] <= ctx["as_of"])
    gaps = _gaps(adm)
    if rule == "max_dose_and_interval":
        if period is None:
            return R(UNCLEAR, "INSUFFICIENT_DETAIL", "dose interval missing on the request", evid)
        ok = dose <= p["max_dose_mg"] and period >= p["min_interval_days"] - 0.5
        return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS",
                 f"{dose:g} mg every {period:g} days (max {p['max_dose_mg']} mg, not more often than every {p['min_interval_days']} days)", evid)
    kg_obs, _ = latest_obs(chart, V.loinc("WEIGHT"), ctx["start"])
    kg = kg_obs["value"] if kg_obs else None
    if rule == "cimzia_label":
        # Cigna and Blue Shield PDFs + FDA label: 400 mg at weeks 0, 2, 4, then 200 mg every 2 weeks
        # or 400 mg not more often than every 4 weeks. Checked on the doses actually given.
        given = sorted((m for m in doses(chart, lambda m: V.med_matches(m, p.get("drug")))
                        if m["date"] and m["date"] <= ctx["as_of"]), key=lambda m: m["date"])
        wrong_load = [m for m in given[:3] if m.get("dose_value") is not None and m["dose_value"] != 400]
        need = 28 if dose == 400 else 14
        too_soon = [g for g in gaps[2:] if g < need]
        if len(adm) < 3 and ctx["phase"] == "initial":
            ok = dose in (200, 400) and not wrong_load
            why = f"{dose:g} mg; loading doses not yet given" + (", but a loading dose was not 400 mg" if wrong_load else "")
        else:
            ok = dose in (200, 400) and gaps[:2] == [14, 14] and not wrong_load and not too_soon
            why = (f"{dose:g} mg, loading weeks 0/2/4 (400 mg each): "
                   f"{'yes' if gaps[:2] == [14, 14] and not wrong_load else 'no'}; "
                   f"after that doses at least {need} days apart: {'yes' if not too_soon else 'no'}")
    elif rule == "orencia_iv_label":
        if kg is None:
            return R(MISSING, "NO_DATA", "no body weight, so the weight-based dose can't be checked", evid)
        want = 500 if kg < 60 else 1000 if kg > 100 else 750
        ok = dose == want and gaps[:2] in ([14, 14], gaps[:2][:len(gaps[:2])]) and all(g >= 28 for g in gaps[2:])
        ok = dose == want and (len(gaps) < 2 or gaps[:2] == [14, 14]) and all(g >= 28 for g in gaps[2:])
        why = f"{dose:g} mg (label {want} mg for {kg:g} kg)"
    elif rule == "simponi_aria_label":
        if kg is None:
            return R(MISSING, "NO_DATA", "no body weight, so the 2 mg/kg limit can't be checked", evid)
        ok = dose <= 2 * kg and (len(gaps) < 1 or gaps[0] == 28) and all(g >= 56 for g in gaps[1:])
        why = f"{dose:g} mg (<= 2 mg/kg = {2 * kg:.0f} mg), weeks 0 and 4 then every 8"
    elif rule == "xolair_asthma_table":
        ige_o, _ = latest_obs(chart, V.loinc("IGE_TOTAL"), ctx["start"])
        if ige_o is None or kg is None:
            return R(MISSING, "NO_DATA", "needs total IgE and body weight for the dosing table", evid)
        want = xolair_table(ige_o["value"], kg)
        ok = want is not None and period is not None and (dose, round(period / 7)) == want
        why = f"{dose:g} mg every {period / 7 if period else '?'} wk; table says {want} for IgE {ige_o['value']:g}, {kg:g} kg"
        return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS", why, evid, N(ctx, "XOLAIR_TABLE"))
    elif rule == "tezspire_label":
        ok = dose == 210 and period is not None and abs(period - 28) < 1
        why = f"{dose:g} mg every {period} days (label 210 mg every 4 weeks)"
    else:
        return R(UNCLEAR, "INSUFFICIENT_DETAIL", "no dosing rule for this drug", evid)
    return R(MET if ok else NOT_MET, "VALUE_OK" if ok else "VALUE_FAILS", why, evid)


def xolair_table(ige, kg):
    """FDA asthma dosing table (age 12+), same as summarize_asthma_output.py. Returns (mg, weeks) or None."""
    if ige < 30 or kg < 30 or kg > 150:
        return None
    w = 0 if kg <= 60 else 1 if kg <= 70 else 2 if kg <= 90 else 3
    table = [(100, [(150, 4), (150, 4), (150, 4), (300, 4)]), (200, [(300, 4), (300, 4), (300, 4), (225, 2)]),
             (300, [(300, 4), (225, 2), (225, 2), (300, 2)]), (400, [(225, 2), (225, 2), (300, 2), None]),
             (500, [(300, 2), (300, 2), (375, 2), None]), (600, [(300, 2), (375, 2), None, None]),
             (700, [(375, 2), None, None, None])]
    for top, ds in table:
        if ige <= top:
            return ds[w]
    return None


# ------------------------------------------------------------------ 11 response
def _resp_one(meas, chart, ctx):
    V = ctx["vocab"]
    if meas == "EXACERBATIONS":
        steroid = V.v["classes"]["systemic_corticosteroids"]
        bursts = [m for m in chart["medications"] if m["kind"] == "request" and not m.get("is_dose_record")
                  and any(V.med_matches(m, s) for s in steroid)]
        span = days(ctx["start"], ctx["as_of"])
        if span <= 0:
            return None
        before = [m for m in bursts if 0 <= days(m["date"], ctx["start"]) <= span]
        after = [m for m in bursts if 0 < days(ctx["start"], m["date"]) <= span]
        return (len(after) < len(before), f"steroid bursts {len(before)} before vs {len(after)} after start", [ev(m) for m in after[:3]])
    loincs = V.loinc(meas)
    base, _ = latest_obs(chart, loincs, ctx["start"])
    last, _ = latest_obs(chart, loincs, ctx["as_of"], after=ctx["start"])
    if last is None:
        return None
    rule = V.measures.get(meas, {})
    b = base["value"] if base else None
    if meas == "CDAI":
        if b is None:
            return None
        ok = last["value"] < b and last["value"] <= 22
    elif meas == "ACT":
        mid = V.measures["ACT"].get("improvement_points", 3)
        improved = b is not None and last["value"] - b >= mid
        controlled_counts = "controlled" in leaf_text(ctx)      # BSC: 'improved and/or controlled'; UHC: only a reduction in symptoms
        if b is None and not controlled_counts:
            return None
        ok = improved or (controlled_counts and last["value"] >= 20)
    elif b is None:
        return None
    else:
        ok = last["value"] > b if rule.get("better") == "higher" else last["value"] < b
    txt = f"{meas} {b if b is not None else '-'} before -> {last['value']:g} latest"
    return (ok, txt, [e for e in (ev(base) if base else None, ev(last)) if e])


def check_response(p, chart, ctx):
    if ctx["as_of"] <= ctx["start"]:
        return R(MISSING, "NO_DATA", "no time on the drug yet, so response can't be judged")
    results = [(m, _resp_one(m, chart, ctx)) for m in p.get("measures") or []]
    got = [(m, r) for m, r in results if r is not None]
    if "as determined by the prescriber" in leaf_text(ctx):
        # the policy leaves 'responded' to the prescriber and defines no measure, so the answer is manual review even when
        # the chart has no scores at all (the reviewer decides; whatever the chart does show is listed for them)
        shown = "; ".join(r[1] for _, r in got) or "no before/after scores for " + ", ".join(p.get("measures") or [])
        return R(UNCLEAR, "INSUFFICIENT_DETAIL", "the policy leaves 'responded' to the prescriber: manual review. Evidence: " + shown,
                 [e for _, r in got for e in r[2]], N(ctx, "PRESCRIBER_RESPONSE"))
    if not got:
        return R(MISSING, "NO_DATA", "no before/after scores for " + ", ".join(p.get("measures") or []))
    good = [(m, r) for m, r in got if r[0]]
    pick = good or got
    notes = (N(ctx, "ACT_CONTROL", "ACT_MID") if "ACT" in (p.get("measures") or []) else []) + (N(ctx, "EXAC_DEF") if "EXACERBATIONS" in (p.get("measures") or []) else [])
    return R(MET if good else NOT_MET, "VALUE_OK" if good else "VALUE_FAILS", "; ".join(r[1] for _, r in pick),
             [e for _, r in pick for e in r[2]], notes)


# ------------------------------------------------------------------ 12, 13
def check_attestation(p, chart, ctx):
    return R(MISSING, "ATTESTATION_REQUIRED", "clinician attestation needed: this is never in a chart")


def check_other(p, chart, ctx):
    return R(MISSING, "NOT_IN_STRUCTURED_DATA", "our charts don't record this; attach documentation")


CHECKS = {"diagnosis": check_diagnosis, "age": check_age, "prescriber_specialty": check_specialty,
          "prior_therapy": check_prior, "current_therapy": check_current, "no_concurrent_drug": check_no_concurrent,
          "lab_threshold": check_lab, "event_count": check_events, "procedure": check_procedure,
          "dosing": check_dosing, "response": check_response, "attestation": check_attestation, "other": check_other}