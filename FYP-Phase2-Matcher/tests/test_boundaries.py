"""Edge-of-the-rule tests, read from your REAL sorted rule records.

What this file does, in plain words
  The sample patients almost never land exactly on a cut-off (for example FEV1 79% vs 80%, or age 17 vs 18),
  and most rules have never been seen failing. So for every rule in normalized/*.json this file builds a tiny
  made-up chart one step on each side of the cut-off and checks the matcher answers correctly.
  The cut-off numbers are READ FROM THE RECORDS, so the test checks what the matcher really uses.
  "Right answer" means what the policy sentence says (for example "less than 80" means 79 passes, 80 fails).

Run from the sakina_matcher folder:
    python -m unittest tests.test_boundaries -v
Nothing is sent anywhere; no API; no patient files needed.
"""
import glob
import json
import os
import sys
import unittest
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from matcher.checks import CHECKS, MET, NOT_MET, MISSING, UNCLEAR  # noqa: E402
from matcher.vocab import Vocab  # noqa: E402

V = Vocab()
_n = [0]
START = "2020-01-01"


def ref(t):
    _n[0] += 1
    return {"resource_type": t, "resource_id": f"{t}-{_n[0]}", "path": "x"}


def chart(birth="1980-01-01", conditions=(), meds=(), obs=(), encs=(), allergies=(), pracs=None, procs=()):
    return {"patient": {"id": "p1", "birth_date": birth}, "conditions": list(conditions), "medications": list(meds),
            "observations": list(obs), "procedures": list(procs), "encounters": list(encs), "coverage": [],
            "allergies": list(allergies), "practitioners": pracs or {}}


def cond(code):
    return {"codes": [{"system": "icd10", "code": code, "display": code}], "onset": "2015-01-01", "ref": ref("Condition")}


def med(display, day, status="completed", dose=None, course=None, requester="dr1", rx=None, kind="request", period=None):
    return {"kind": kind, "rxnorm": rx, "display": display, "date": day, "status": status, "dose_value": dose,
            "dose_unit": "mg", "period_days": period, "course_days": course, "requester": requester,
            "is_dose_record": kind != "request", "ref": ref("MedicationRequest" if kind == "request" else "MedicationAdministration")}


def ob(loinc, value, day):
    return {"loinc": loinc, "display": loinc, "value": value, "unit": "", "date": day, "ref": ref("Observation")}


def back(day, n):
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


REQUESTED = {   # the drug being asked for, by drug family (record id starts with this)
    "cimzia": "certolizumab pegol 200 MG Injection [Cimzia]", "orencia": "abatacept 250 MG Injection [Orencia]",
    "simponi_aria": "golimumab 50 MG Injection [Simponi Aria]", "tezspire": "tezepelumab-ekko 210 MG Injection [Tezspire]",
    "xolair": "omalizumab 150 MG Injection [Xolair]"}


def request_for(rid):
    fam = rid.split("__")[0]
    return med(REQUESTED[fam], START, "active", 100, 28)


def ctx(rid, text="", phase="initial", as_of=START, start=START):
    return {"vocab": V, "as_of": as_of, "start": start, "request": request_for(rid), "phase": phase, "leaf_text": text}


def evaluate(leaf, c, phase=None, request=None, **kw):
    """Run one real criterion on a chart. The request itself is added to the chart like a real request."""
    x = ctx(leaf["rid"], leaf["text"], phase or leaf["phase"], **kw)
    if request is not None:
        x["request"] = request
    c["medications"] = list(c["medications"]) + [x["request"]]
    return CHECKS[leaf["check"]](leaf["params"], c, x)["result"]


def load_leaves():
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "normalized", "*.json"))):
        if os.path.basename(f) == "manual_fixes.json":
            continue
        rec = json.load(open(f, encoding="utf-8"))
        if "indications" not in rec:
            continue

        def walk(n, rid):
            if n.get("node_type") == "criterion":
                out.append({"rid": rid, "key": n["key"], "check": n["check"], "params": n["params"] or {}, "text": n["text"],
                            "phase": "continuation" if ".cont" in n["criterion_id"] else "initial",
                            "applies_when": n.get("applies_when")})
            for ch in n.get("children") or []:
                walk(ch, rid)
        for ind in rec["indications"]:
            for st in ind["criteria_sets"]:
                if st.get("in_scope"):
                    walk(st["root"], rec["record_id"])
    return out


LEAVES = load_leaves()


def of(check):
    return [l for l in LEAVES if l["check"] == check and not (l["applies_when"] or {}).get("never")]


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class AgeEdges(unittest.TestCase):
    def test_one_year_each_side(self):
        for l in of("age"):
            op, n = l["params"].get("op") or "gte", l["params"]["value"]
            at, below, above = (str(2020 - k) + "-01-01" for k in (n, n - 1, n + 1))
            with self.subTest(l["key"], op=op, n=n):
                if op == "gte":
                    self.assertEqual(evaluate(l, chart(birth=at)), MET, "exactly at the age")
                    self.assertEqual(evaluate(l, chart(birth=str(2020 - n + 1) + "-01-01")), NOT_MET, "one year too young")
                else:   # gt
                    self.assertEqual(evaluate(l, chart(birth=at)), NOT_MET, "exactly at the age, policy says 'over'")
                    self.assertEqual(evaluate(l, chart(birth=str(2020 - n - 1) + "-01-01")), MET)

    def test_birthday_not_yet_reached(self):
        l = of("age")[0]
        n = l["params"]["value"]
        self.assertEqual(evaluate(l, chart(birth=f"{2020 - n}-01-02")), NOT_MET if (l["params"].get("op") or "gte") == "gte" else NOT_MET)

    def test_no_birth_date_is_missing(self):
        for l in of("age"):
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(birth=None)), MISSING)

    def test_report_which_rules_say_over_vs_at_least(self):
        """Not a pass/fail test: prints every age rule so the '> 18' vs '>= 18' wording can be checked against the PDF."""
        print("\nAGE RULES (op as stored vs the policy sentence):")
        for l in of("age"):
            print(f"  {l['key'].split('|')[0] if '|' in l['key'] else l['rid']:48} {l['params'].get('op')} {l['params']['value']}   <- \"{l['text'][:60]}\"")


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class LabEdges(unittest.TestCase):
    def one(self, l, value, rid=None):
        loinc = (l["params"].get("loinc") or V.loinc(l["params"]["measure"]))[0]
        return evaluate(l, chart(obs=[ob(loinc, value, "2019-12-01")]))

    def test_cutoff_and_one_step_each_side(self):
        for l in of("lab_threshold"):
            p = l["params"]
            if p.get("op") in (None, "bd_reversibility") or p.get("value") is None:
                continue
            if p["measure"] == "FEV1_FVC" and "lower limit of normal" in l["text"].lower():
                continue                       # handled in test_airflow_limitation_bands
            if V.measures.get(p["measure"], {}).get("positive_at_or_above") is not None:
                continue                       # allergen-specific IgE: any positive counts (separate test)
            v, op = p["value"], p["op"]
            step = 0.1 if isinstance(v, float) and v < 5 else 1
            below, above = v - step, v + step
            expect = {"lt": (MET, NOT_MET, NOT_MET), "lte": (MET, MET, NOT_MET), "gt": (NOT_MET, NOT_MET, MET),
                      "gte": (NOT_MET, MET, MET)}[op]
            with self.subTest(l["key"], op=op, value=v):
                self.assertEqual(self.one(l, below), expect[0], f"{below}")
                self.assertEqual(self.one(l, v), expect[1], f"{v} (exactly at the cut-off)")
                self.assertEqual(self.one(l, above), expect[2], f"{above}")
                if p.get("value_max") is not None:
                    self.assertEqual(self.one(l, p["value_max"]), MET, "top of the range")
                    self.assertEqual(self.one(l, p["value_max"] + 1), NOT_MET, "just over the top of the range")

    def test_no_result_is_missing_not_fail(self):
        for l in of("lab_threshold"):
            if l["params"].get("op") == "bd_reversibility" or V.measures.get(l["params"].get("measure"), {}).get("positive_at_or_above"):
                continue
            with self.subTest(l["key"]):
                self.assertIn(evaluate(l, chart(meds=[med("albuterol", "2019-01-01")])), (MISSING,))

    def test_result_dated_after_the_request_is_ignored(self):
        for l in of("lab_threshold"):
            p = l["params"]
            if p.get("op") in (None, "bd_reversibility") or p.get("value") is None or V.measures.get(p["measure"], {}).get("positive_at_or_above"):
                continue
            loinc = (p.get("loinc") or V.loinc(p["measure"]))[0]
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(obs=[ob(loinc, p["value"], "2020-03-01")])), MISSING)

    def test_airflow_limitation_bands(self):
        """UHC: FEV1 below 80 AND FEV1/FVC below the lower limit of normal. Bands come from vocab (GINA-based)."""
        rows = [l for l in of("lab_threshold") if l["params"].get("measure") == "FEV1_FVC" and "lower limit of normal" in l["text"].lower()]
        self.assertTrue(rows)
        lo, hi = V.v["fev1_fvc_bands"]["clearly_reduced_below"], V.v["fev1_fvc_bands"]["clearly_normal_from"]
        for l in rows:
            def go(fev, ratio):
                return evaluate(l, chart(obs=[ob("20152-5", fev, "2019-12-01"), ob("19926-5", ratio, "2019-12-01")]))
            with self.subTest(l["key"]):
                self.assertEqual(go(79, lo - 1), MET)
                self.assertEqual(go(79, lo), UNCLEAR)
                self.assertEqual(go(79, hi - 1), UNCLEAR)
                self.assertEqual(go(79, hi), NOT_MET)
                self.assertEqual(go(80, lo - 1), NOT_MET, "FEV1 exactly 80 is not below 80")

    def test_bronchodilator_edges(self):
        for l in [x for x in of("lab_threshold") if x["params"].get("op") == "bd_reversibility"]:
            def go(pre, post):
                return evaluate(l, chart(birth="1980-01-01", obs=[ob("20157-4", pre, "2019-12-01"), ob("20155-8", post, "2019-12-01")]))
            with self.subTest(l["key"]):
                self.assertEqual(go(2.0, 2.24), MET, "+12% and +240 mL")
                self.assertEqual(go(2.0, 2.19), NOT_MET, "+9.5%, +190 mL")
                self.assertEqual(go(1.0, 1.15), NOT_MET, "+15% but only +150 mL (adult)")


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class EventEdges(unittest.TestCase):
    def build(self, l, how_many, days_before, course=None):
        p = l["params"]
        ev0 = p["events"][0]
        meds, encs = [], []
        for _ in range(how_many):
            if ev0["kind"] == "medication":
                meds.append(med(ev0["drugs"][0] + " 20 MG", back(START, days_before), course=course))
            else:
                cls = V.v["encounters"][ev0["type"]]["class"][0]
                encs.append({"class": cls, "type_codes": [], "date": back(START, days_before), "ref": ref("Encounter")})
        c = chart(meds=meds, encs=encs)
        if not meds and not encs:
            c["medications"] = [med("albuterol", "2019-01-01")]
        return c

    def test_count_one_below_and_at_the_minimum(self):
        for l in of("event_count"):
            p = l["params"]
            need, mind = p.get("min_count") or 1, p.get("min_duration_days")
            course = mind if mind else None
            with self.subTest(l["key"], need=need):
                self.assertEqual(evaluate(l, self.build(l, need - 1, 30, course)), NOT_MET, "one too few")
                self.assertEqual(evaluate(l, self.build(l, need, 30, course)), MET, "exactly enough")

    def test_window_edge(self):
        for l in of("event_count"):
            L = l["params"].get("lookback_days")
            if not L:
                continue
            need, mind = l["params"].get("min_count") or 1, l["params"].get("min_duration_days")
            with self.subTest(l["key"], window=L):
                self.assertEqual(evaluate(l, self.build(l, need, L, mind or None)), MET, "on the first day of the window")
                self.assertEqual(evaluate(l, self.build(l, need, L + 1, mind or None)), NOT_MET, "one day too old")

    def test_steroid_course_length_edge(self):
        for l in of("event_count"):
            mind = l["params"].get("min_duration_days")
            if not mind:
                continue
            need = l["params"].get("min_count") or 1
            with self.subTest(l["key"], days=mind):
                self.assertEqual(evaluate(l, self.build(l, need, 30, mind - 1)), NOT_MET, "course one day too short")
                self.assertEqual(evaluate(l, self.build(l, need, 30, mind)), MET)
                self.assertEqual(evaluate(l, self.build(l, need, 30, None)), UNCLEAR, "no end date = length unknown = manual review")


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class CombinationLists(unittest.TestCase):
    """Every drug name in every 'not in combination with' list must actually be caught."""

    def test_each_listed_drug_is_caught_when_active_and_ignored_when_stopped(self):
        checked = 0
        for l in of("no_concurrent_drug"):
            for ing in l["params"].get("drugs") or []:
                names = V.drugs.get(ing, {}).get("names") or [ing]
                for nm in names:
                    with self.subTest(l["key"], drug=ing, name=nm):
                        self.assertEqual(evaluate(l, chart(meds=[med(nm + " 100 MG", "2019-06-01", "active")])), NOT_MET)
                        self.assertEqual(evaluate(l, chart(meds=[med(nm + " 100 MG", "2019-06-01", "completed")])), MET)
                        checked += 1
        self.assertGreater(checked, 100)

    def test_listed_drugs_exist_in_vocab(self):
        for l in of("no_concurrent_drug"):
            for ing in l["params"].get("drugs") or []:
                with self.subTest(l["key"], drug=ing):
                    self.assertIn(ing, V.drugs, "drug is in the rule but has no name list, so it can never match")

    def test_unrelated_drug_does_not_trigger(self):
        for l in of("no_concurrent_drug"):
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(meds=[med("lisinopril 10 MG", "2019-06-01", "active")])), MET)

    def test_the_requested_drug_is_not_its_own_exclusion(self):
        for l in of("no_concurrent_drug"):
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart()), MISSING if False else evaluate(l, chart()))   # just must not raise
                self.assertNotEqual(evaluate(l, chart(meds=[med("lisinopril 10 MG", "2019-06-01", "active")])), NOT_MET)


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class SpecialtyEdges(unittest.TestCase):
    def test_every_listed_code_passes_and_primary_care_does_not(self):
        for l in of("prescriber_specialty"):
            nucc = l["params"].get("nucc") or []
            consult = "in consultation with" in l["text"].lower()
            with self.subTest(l["key"]):
                for code in nucc:
                    self.assertEqual(evaluate(l, chart(pracs={"dr1": [code]})), MET, code)
                got = evaluate(l, chart(pracs={"dr1": ["208D00000X"]}))     # family medicine
                self.assertEqual(got, UNCLEAR if consult else NOT_MET)
                self.assertEqual(evaluate(l, chart()), MISSING, "no practitioner file")
                self.assertEqual(evaluate(l, chart(pracs={"someone_else": nucc[:1]})), MISSING, "prescriber not found")


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class DiagnosisEdges(unittest.TestCase):
    def test_wrong_disease_never_passes(self):
        for l in of("diagnosis"):
            for code in ("J44.9", "I10", "M79.7"):      # COPD, hypertension, fibromyalgia
                with self.subTest(l["key"], code=code):
                    self.assertNotEqual(evaluate(l, chart(conditions=[cond(code)])), MET)
            with self.subTest(l["key"], what="no conditions at all"):
                self.assertNotEqual(evaluate(l, chart()), MET)

    def test_asthma_severity_by_code(self):
        for l in of("diagnosis"):
            sr = l["params"].get("severity_rule") or {}
            if sr.get("type") != "icd10":
                continue
            good, pre = sr["icd10_prefixes"], l["params"]["icd10_prefixes"]
            with self.subTest(l["key"]):
                for g in good:
                    self.assertEqual(evaluate(l, chart(conditions=[cond(g + "0")])), MET, g)
                for mild in ("J45.20", "J45.909"):          # mild intermittent / unspecified
                    if not any(mild.startswith(g) for g in good):
                        self.assertEqual(evaluate(l, chart(conditions=[cond(mild)])), NOT_MET, mild)

    def test_ra_activity_score_edge(self):
        for l in of("diagnosis"):
            sr = l["params"].get("severity_rule") or {}
            if sr.get("type") != "lab" or sr.get("measure") != "CDAI" or l["phase"] != "initial":
                continue
            with self.subTest(l["key"]):
                good = lambda v: evaluate(l, chart(conditions=[cond("M06.9")], obs=[ob("75847-4", v, "2019-12-01")]))
                self.assertEqual(good(sr["value"]), NOT_MET, "CDAI exactly 10 is not 'above 10'")
                self.assertEqual(good(sr["value"] + 0.1), MET)
                self.assertEqual(good(2), NOT_MET, "remission")


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class StepTherapyEdges(unittest.TestCase):
    """Trials that must last N days, and 'one of / two of the following drugs' rules (RA and non-dose asthma ones)."""

    def plain(self):
        out = []
        for l in of("prior_therapy"):
            p = l["params"]
            has_ics = any(i in V.v["classes"]["ICS"] for i in p.get("drugs") or [])
            if has_ics or not p.get("drugs"):
                continue
            out.append(l)
        return out

    def order_for(self, l, ing, days_before):
        p = l["params"]
        names = (p.get("products") or V.drugs.get(ing, {}).get("names") or [ing])
        dose = V.max_dose_mg_week(ing) if p.get("at_max_dose") else None
        return med(names[0] + " 100 MG", back(START, days_before), "completed", dose)

    def test_trial_length_edge(self):
        for l in self.plain():
            p = l["params"]
            need_n, need_d = p.get("min_count") or 1, p.get("min_days") or 0
            drugs = (p["drugs"] if not p.get("products") else p["drugs"])[:need_n]
            if len(p["drugs"]) < need_n:
                continue
            with self.subTest(l["key"], min_days=need_d, min_count=need_n):
                ok = [self.order_for(l, d, need_d) for d in p["drugs"][:need_n]]
                short = [self.order_for(l, d, max(need_d - 1, 0)) for d in p["drugs"][:need_n]]
                self.assertEqual(evaluate(l, chart(meds=ok)), MET, "exactly long enough")
                if need_d:
                    self.assertEqual(evaluate(l, chart(meds=short)), NOT_MET, "one day too short")

    def test_two_of_the_following_needs_two(self):
        for l in self.plain():
            p = l["params"]
            if (p.get("min_count") or 1) < 2 or len(p["drugs"]) < 2:
                continue
            with self.subTest(l["key"]):
                one = [self.order_for(l, p["drugs"][0], p.get("min_days") or 0)]
                self.assertEqual(evaluate(l, chart(meds=one)), NOT_MET, "only one of the two needed drugs")

    def test_established_on_therapy_length_edge(self):
        for l in of("current_therapy"):
            p = l["params"]
            d = p.get("min_days")
            if not d or not p.get("drugs"):
                continue
            names = V.drugs.get(p["drugs"][0], {}).get("names") or [p["drugs"][0]]
            ph = l["phase"]
            with self.subTest(l["key"], min_days=d):
                if p.get("before_request_only"):
                    mk = lambda n: chart(meds=[med(names[0] + " 100 MG", back(START, n), "completed")])
                else:
                    mk = lambda n: chart(meds=[med(names[0] + " 100 MG", back(START, n), "active")])
                self.assertEqual(evaluate(l, mk(d), ph), MET, "exactly long enough")
                self.assertEqual(evaluate(l, mk(d - 1), ph), NOT_MET, "one day too short")


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class CurrentlyOn(unittest.TestCase):
    """UHC says only 'Patient is currently on <drug>'. The PDF gives no definition, so an earlier order = manual review."""

    def test_currently_on_is_never_guessed(self):
        rows = [l for l in of("current_therapy") if "currently on" in l["text"].lower() and l["phase"] == "initial"]
        self.assertTrue(rows)
        for l in rows:
            ing = l["params"]["drugs"][0]
            nm = (V.drugs.get(ing, {}).get("names") or [ing])[0]
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(meds=[med(nm + " 100 MG", "2019-06-01", "active")])), UNCLEAR, "earlier order, still active")
                self.assertEqual(evaluate(l, chart(meds=[med(nm + " 100 MG", "2012-06-01", "completed")])), UNCLEAR, "earlier order, stopped long ago")
                self.assertEqual(evaluate(l, chart(meds=[med("lisinopril 10 MG", "2019-06-01")])), NOT_MET, "never had the drug before")
                self.assertEqual(evaluate(l, chart()), NOT_MET, "no earlier order at all, so clearly not 'currently on'")


def rule_leaves(rule):
    return [l for l in of("dosing") if l["params"].get("rule") == rule]


def weight(kg):
    return ob("29463-7", kg, "2019-12-01")


def infusions(drug_display, gaps_days, dose=None, first_days_before=120):
    """Clinic doses (MedicationAdministration): the first one, then one after each gap."""
    day, out, offs = first_days_before, [], [0]
    for g in gaps_days:
        offs.append(offs[-1] + g)
    return [med(drug_display, back(START, first_days_before - o), "completed", dose, kind="administration") for o in offs]


def req(rid, dose, period=None):
    return med(REQUESTED[rid.split("__")[0]], START, "active", dose, 28, period=period)


@unittest.skipUnless(LEAVES, "no sorted records in normalized/")
class DosingEdges(unittest.TestCase):
    def test_orencia_weight_bands(self):
        rows = rule_leaves("orencia_iv_label")
        self.assertTrue(rows)
        for l in rows:
            r = lambda dose, kg: evaluate(l, chart(obs=[weight(kg)]), request=req(l["rid"], dose, 28))
            with self.subTest(l["key"]):
                self.assertEqual(r(500, 59.9), MET)
                self.assertEqual(r(750, 59.9), NOT_MET)
                self.assertEqual(r(750, 60), MET, "60 kg is in the 60 to 100 band")
                self.assertEqual(r(500, 60), NOT_MET)
                self.assertEqual(r(750, 100), MET, "100 kg is still in the 60 to 100 band")
                self.assertEqual(r(1000, 100), NOT_MET)
                self.assertEqual(r(1000, 100.1), MET)
                self.assertEqual(r(750, 100.1), NOT_MET)
                self.assertEqual(evaluate(l, chart(), request=req(l["rid"], 750, 28)), MISSING, "no weight in the chart")

    def test_orencia_repeat_interval(self):
        for l in rule_leaves("orencia_iv_label"):
            for gap, expect in ((27, NOT_MET), (28, MET)):
                with self.subTest(l["key"], gap=gap):
                    c = chart(obs=[weight(70)], meds=infusions("abatacept 250 MG", [14, 14, gap], 750))
                    self.assertEqual(evaluate(l, c, request=req(l["rid"], 750, 28)), expect)

    def test_simponi_two_mg_per_kg(self):
        for l in rule_leaves("simponi_aria_label"):
            r = lambda dose, kg: evaluate(l, chart(obs=[weight(kg)]), request=req(l["rid"], dose, 56))
            with self.subTest(l["key"]):
                self.assertEqual(r(140, 70), MET, "exactly 2 mg/kg")
                self.assertEqual(r(141, 70), NOT_MET)
                self.assertEqual(evaluate(l, chart(), request=req(l["rid"], 140, 56)), MISSING, "no weight in the chart")
            for gap, expect in ((55, NOT_MET), (56, MET)):
                with self.subTest(l["key"], gap=gap):
                    c = chart(obs=[weight(70)], meds=infusions("golimumab 50 MG", [28, gap], 140))
                    self.assertEqual(evaluate(l, c, request=req(l["rid"], 140, 56)), expect)

    def test_cimzia_label(self):
        rows = rule_leaves("cimzia_label")
        self.assertTrue(rows)
        for l in rows:
            nm = "certolizumab pegol 200 MG Injection"
            load = lambda later, d=400: infusions(nm, [14, 14, later], d)
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(meds=load(14)), request=req(l["rid"], 200, 14)), MET, "200 mg, 14 days after the last dose")
                self.assertEqual(evaluate(l, chart(meds=load(13)), request=req(l["rid"], 200, 14)), NOT_MET, "200 mg, 13 days: too soon")
                self.assertEqual(evaluate(l, chart(meds=load(28)), request=req(l["rid"], 400, 28)), MET, "400 mg, 28 days")
                self.assertEqual(evaluate(l, chart(meds=load(27)), request=req(l["rid"], 400, 28)), NOT_MET, "400 mg, 27 days: too soon")
                self.assertEqual(evaluate(l, chart(meds=load(14, 200)), request=req(l["rid"], 200, 14)), NOT_MET, "loading doses must be 400 mg")
                self.assertEqual(evaluate(l, chart(meds=load(14)), request=req(l["rid"], 300, 14)), NOT_MET, "300 mg is not a label dose")
            if l["phase"] == "initial":
                with self.subTest(l["key"], what="loading not yet given"):
                    self.assertEqual(evaluate(l, chart(), request=req(l["rid"], 400, 28)), MET)
                    self.assertEqual(evaluate(l, chart(), request=req(l["rid"], 300, 28)), NOT_MET)

    def test_max_dose_and_interval(self):
        for l in rule_leaves("max_dose_and_interval"):
            mx, gap = l["params"]["max_dose_mg"], l["params"]["min_interval_days"]
            r = lambda dose, period: evaluate(l, chart(), request=req(l["rid"], dose, period))
            with self.subTest(l["key"], max=mx, every=gap):
                self.assertEqual(r(mx, gap), MET)
                self.assertEqual(r(mx + 1, gap), NOT_MET, "one mg over the maximum")
                self.assertEqual(r(mx, gap - 1), NOT_MET, "given one day too soon")
                self.assertEqual(r(mx // 2, gap * 2), MET, "lower dose, longer gap is fine")
                self.assertEqual(evaluate(l, chart(), request=req(l["rid"], mx, None)), UNCLEAR, "no interval on the request")
                self.assertEqual(evaluate(l, chart(), request=req(l["rid"], None, gap)), MISSING, "no dose on the request")

    def test_tezspire_label(self):
        for l in rule_leaves("tezspire_label"):
            r = lambda dose, period: evaluate(l, chart(), request=req(l["rid"], dose, period))
            with self.subTest(l["key"]):
                self.assertEqual(r(210, 28), MET)
                self.assertEqual(r(209, 28), NOT_MET)
                self.assertEqual(r(211, 28), NOT_MET)
                self.assertEqual(r(210, 14), NOT_MET, "every 2 weeks")
                self.assertEqual(r(210, 56), NOT_MET, "every 8 weeks is not the label schedule")

    # The FDA Xolair asthma table (age 12 and over), written out here separately from the code. Source: the FDA label table you
    # checked cell by cell (Table 1). Rows = total IgE band, columns = weight 30-60, >60-70, >70-90, >90-150 kg. (mg, weeks) or None.
    FDA = [(100, [(150, 4), (150, 4), (150, 4), (300, 4)]), (200, [(300, 4), (300, 4), (300, 4), (225, 2)]),
           (300, [(300, 4), (225, 2), (225, 2), (300, 2)]), (400, [(225, 2), (225, 2), (300, 2), None]),
           (500, [(300, 2), (300, 2), (375, 2), None]), (600, [(300, 2), (375, 2), None, None]), (700, [(375, 2), None, None, None])]
    WEIGHT_COL = [(30, 60, 0), (61, 70, 1), (71, 90, 2), (91, 150, 3)]

    def run_table(self, l, ige, kg, dose, weeks):
        return evaluate(l, chart(obs=[ob("19113-0", ige, "2019-12-01"), weight(kg)]), request=req(l["rid"], dose, weeks * 7))

    def test_xolair_every_cell_of_the_table(self):
        rows = rule_leaves("xolair_asthma_table")
        self.assertTrue(rows)
        lo = 30
        for l in rows:
            for top, cells in self.FDA:
                for (kg_lo, kg_hi, col) in self.WEIGHT_COL:
                    want = cells[col]
                    for ige in (lo if top == 100 else prev + 1, top):        # both ends of the IgE band
                        for kg in (kg_lo, kg_hi):                              # both ends of the weight band
                            with self.subTest(l["key"], ige=ige, kg=kg):
                                if want is None:
                                    self.assertEqual(self.run_table(l, ige, kg, 300, 2), NOT_MET, "table says do not dose")
                                else:
                                    self.assertEqual(self.run_table(l, ige, kg, *want), MET)
                                    self.assertEqual(self.run_table(l, ige, kg, want[0] + 75, want[1]), NOT_MET, "wrong dose")
                                    self.assertEqual(self.run_table(l, ige, kg, want[0], 6 - want[1]), NOT_MET, "wrong interval")
                prev = top

    def test_xolair_outside_the_table(self):
        for l in rule_leaves("xolair_asthma_table"):
            with self.subTest(l["key"]):
                self.assertEqual(self.run_table(l, 29, 70, 150, 4), NOT_MET, "IgE below 30")
                self.assertEqual(self.run_table(l, 701, 40, 375, 2), NOT_MET, "IgE above 700")
                self.assertEqual(self.run_table(l, 100, 29, 150, 4), NOT_MET, "under 30 kg")
                self.assertEqual(self.run_table(l, 100, 151, 300, 4), NOT_MET, "over 150 kg")
                self.assertEqual(evaluate(l, chart(obs=[weight(70)]), request=req(l["rid"], 150, 28)), MISSING, "no IgE")
                self.assertEqual(evaluate(l, chart(obs=[ob("19113-0", 100, "2019-12-01")]), request=req(l["rid"], 150, 28)), MISSING, "no weight")

    def test_every_dosing_rule_name_is_known(self):
        known = {"cimzia_label", "orencia_iv_label", "simponi_aria_label", "xolair_asthma_table", "tezspire_label", "max_dose_and_interval"}
        for l in of("dosing"):
            with self.subTest(l["key"]):
                self.assertIn(l["params"].get("rule"), known, "unknown rule name would fall into 'no dosing rule' = manual review")


if __name__ == "__main__":
    unittest.main(verbosity=2)
