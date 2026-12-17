"""Small hand-made tests: one tiny made-up chart per situation, with the answer we expect.

Run from the sakina_matcher folder:   python -m unittest discover tests -v
No real patient files needed. These test the matcher LOGIC; the accuracy score tests the data.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from matcher.checks import CHECKS, MET, NOT_MET, MISSING, UNCLEAR, NA  # noqa: E402
from matcher.engine import roll_up, eval_node  # noqa: E402
from matcher.vocab import Vocab  # noqa: E402

V = Vocab()
_n = [0]


def ref(t):
    _n[0] += 1
    return {"resource_type": t, "resource_id": f"{t}-{_n[0]}", "path": "x"}


def chart(birth="1980-01-01", conditions=(), meds=(), obs=(), procs=(), encs=(), allergies=(), pracs=None):
    return {"patient": {"id": "p1", "birth_date": birth}, "conditions": list(conditions), "medications": list(meds),
            "observations": list(obs), "procedures": list(procs), "encounters": list(encs),
            "coverage": [], "allergies": list(allergies), "practitioners": pracs or {}}


def cond(code, onset="2015-01-01"):
    return {"codes": [{"system": "icd10", "code": code, "display": code}], "onset": onset, "ref": ref("Condition")}


def med(display, date, status="completed", dose=None, period=None, kind="request", requester="dr1", rx=None):
    return {"kind": kind, "rxnorm": rx, "display": display, "date": date, "status": status, "dose_value": dose,
            "dose_unit": "mg", "period_days": period, "requester": requester, "is_dose_record": kind != "request",
            "ref": ref("MedicationRequest" if kind == "request" else "MedicationAdministration")}


def ob(loinc, value, date, unit=""):
    return {"loinc": loinc, "display": loinc, "value": value, "unit": unit, "date": date, "ref": ref("Observation")}


REQ = med("certolizumab pegol 200 MG Injection", "2020-01-01", "active", 400, 28)


def ctx(as_of="2020-01-01", start="2020-01-01", phase="initial", request=REQ):
    return {"vocab": V, "as_of": as_of, "start": start, "request": request, "phase": phase}


def run(check, params, c, **kw):
    return CHECKS[check](params, c, ctx(**kw))["result"]


class RollUp(unittest.TestCase):
    def test_and(self):
        self.assertEqual(roll_up("ALL", [MET, MET]), MET)
        self.assertEqual(roll_up("ALL", [MET, NOT_MET, MISSING]), NOT_MET)
        self.assertEqual(roll_up("ALL", [MET, MISSING, UNCLEAR]), MISSING)
        self.assertEqual(roll_up("ALL", [MET, UNCLEAR]), UNCLEAR)

    def test_or(self):
        self.assertEqual(roll_up("ANY", [NOT_MET, MET]), MET)
        self.assertEqual(roll_up("ANY", [NOT_MET, MISSING]), MISSING)
        self.assertEqual(roll_up("ANY", [NOT_MET, NOT_MET]), NOT_MET)

    def test_missing_never_becomes_not_met(self):
        self.assertNotEqual(roll_up("ALL", [MISSING, MISSING]), NOT_MET)
        self.assertNotEqual(roll_up("ANY", [MISSING, UNCLEAR]), NOT_MET)

    def test_not_applicable_ignored(self):
        self.assertEqual(roll_up("ALL", [NA, MET]), MET)
        self.assertEqual(roll_up("ALL", [NA, NA]), NA)

    def test_waiver_is_not_applicable(self):
        node = {"node_type": "criterion", "key": "k", "criterion_id": "c", "text": "t", "check": "other",
                "params": {}, "applies_when": {"never": True}}
        self.assertEqual(eval_node(node, chart(), ctx())["result"], NA)

    def test_attested_counts_attestation_as_met(self):
        node = {"node_type": "group", "operator": "ALL", "children": [
            {"node_type": "criterion", "key": "a", "criterion_id": "a", "text": "", "check": "attestation", "params": {}}]}
        self.assertEqual(eval_node(node, chart(), ctx())["result"], MISSING)
        self.assertEqual(eval_node(node, chart(), ctx(), attested=True)["result"], MET)


class Diagnosis(unittest.TestCase):
    P = {"icd10_prefixes": ["M05", "M06"], "severity_rule": {"type": "lab", "measure": "CDAI", "op": "gt", "value": 10}}

    def test_met(self):
        self.assertEqual(run("diagnosis", self.P, chart(conditions=[cond("M06.9")], obs=[ob("75847-4", 25, "2019-12-01")])), MET)

    def test_not_severe(self):
        self.assertEqual(run("diagnosis", self.P, chart(conditions=[cond("M06.9")], obs=[ob("75847-4", 8, "2019-12-01")])), NOT_MET)

    def test_no_score_is_missing(self):
        self.assertEqual(run("diagnosis", self.P, chart(conditions=[cond("M06.9")])), MISSING)

    def test_conflicting_scores_unclear(self):
        c = chart(conditions=[cond("M06.9")], obs=[ob("75847-4", 25, "2019-12-01"), ob("75847-4", 5, "2019-12-01")])
        self.assertEqual(run("diagnosis", self.P, c), UNCLEAR)

    def test_wrong_disease(self):
        self.assertEqual(run("diagnosis", {"icd10_prefixes": ["J45"]}, chart(conditions=[cond("M06.9")])), NOT_MET)

    def test_asthma_severity_by_code(self):
        p = {"icd10_prefixes": ["J45"], "severity_rule": {"type": "icd10", "icd10_prefixes": ["J45.4", "J45.5"]}}
        self.assertEqual(run("diagnosis", p, chart(conditions=[cond("J45.50")])), MET)
        self.assertEqual(run("diagnosis", p, chart(conditions=[cond("J45.909")])), NOT_MET)


class Age(unittest.TestCase):
    def test_age(self):
        self.assertEqual(run("age", {"op": "gte", "value": 18}, chart(birth="2002-01-01")), MET)
        self.assertEqual(run("age", {"op": "gt", "value": 18}, chart(birth="2001-01-01")), MET)
        self.assertEqual(run("age", {"op": "gt", "value": 18}, chart(birth="2001-01-02")), NOT_MET)


class Specialty(unittest.TestCase):
    P = {"specialties": ["rheumatologist"], "nucc": ["207RR0500X"]}

    def test_rheum(self):
        self.assertEqual(run("prescriber_specialty", self.P, chart(pracs={"dr1": ["207RR0500X"]})), MET)

    def test_gp(self):
        self.assertEqual(run("prescriber_specialty", self.P, chart(pracs={"dr1": ["208D00000X"]})), NOT_MET)

    def test_no_file(self):
        self.assertEqual(run("prescriber_specialty", self.P, chart()), MISSING)


class PriorTherapy(unittest.TestCase):
    P = {"drugs": ["methotrexate"], "min_days": 90, "at_max_dose": True, "min_count": 1, "intolerance_counts": True}

    def test_long_enough_at_max_dose(self):
        c = chart(meds=[med("Methotrexate 2.5 MG Oral Tablet", "2019-01-01", dose=20), REQ])
        self.assertEqual(run("prior_therapy", self.P, c), MET)

    def test_never_at_max_dose(self):
        c = chart(meds=[med("Methotrexate 2.5 MG Oral Tablet", "2019-01-01", dose=10), REQ])
        self.assertEqual(run("prior_therapy", self.P, c), NOT_MET)

    def test_too_short(self):
        c = chart(meds=[med("Methotrexate 2.5 MG Oral Tablet", "2019-11-01", dose=20), REQ])
        self.assertEqual(run("prior_therapy", self.P, c), NOT_MET)

    def test_intolerance_counts(self):
        al = {"codes": [{"code": "6851", "display": "methotrexate"}], "ref": ref("AllergyIntolerance")}
        self.assertEqual(run("prior_therapy", self.P, chart(meds=[REQ], allergies=[al])), MET)

    def test_preferred_brand_only(self):
        p = {"drugs": ["infliximab"], "products": ["inflectra", "avsola", "renflexis"], "min_count": 1}
        remicade = chart(meds=[med("infliximab 100 MG Injection [Remicade]", "2019-01-01"), REQ])
        inflectra = chart(meds=[med("Infliximab-dyyb 100 MG Injection [Inflectra]", "2019-01-01"), REQ])
        self.assertEqual(run("prior_therapy", p, remicade), NOT_MET)
        self.assertEqual(run("prior_therapy", p, inflectra), MET)

    def test_needs_two_drugs(self):
        p = {"drugs": ["adalimumab", "etanercept", "upadacitinib"], "min_count": 2}
        one = chart(meds=[med("adalimumab 40 MG [Humira]", "2019-01-01"), REQ])
        two = chart(meds=[med("adalimumab 40 MG [Humira]", "2019-01-01"), med("etanercept 50 MG [Enbrel]", "2019-03-01"), REQ])
        self.assertEqual(run("prior_therapy", p, one), NOT_MET)
        self.assertEqual(run("prior_therapy", p, two), MET)


class CurrentTherapy(unittest.TestCase):
    def test_request_itself_does_not_count(self):
        p = {"drugs": ["certolizumab"], "before_request_only": True}
        self.assertEqual(run("current_therapy", p, chart(meds=[REQ])), NOT_MET)

    def test_renewal_six_months(self):
        p = {"drugs": ["certolizumab"], "before_request_only": True, "min_days": 180}
        dose = med("certolizumab pegol 200 MG Injection", "2020-01-01", kind="administration")
        self.assertEqual(run("current_therapy", p, chart(meds=[REQ, dose]), as_of="2020-08-01", phase="continuation"), MET)
        self.assertEqual(run("current_therapy", p, chart(meds=[REQ, dose]), as_of="2020-03-01", phase="continuation"), NOT_MET)

    def test_concomitant_mtx(self):
        p = {"drugs": ["methotrexate"]}
        self.assertEqual(run("current_therapy", p, chart(meds=[med("Methotrexate 2.5 MG", "2019-01-01", "active"), REQ])), MET)
        self.assertEqual(run("current_therapy", p, chart(meds=[med("Methotrexate 2.5 MG", "2019-01-01", "stopped"), REQ])), NOT_MET)


class NoConcurrent(unittest.TestCase):
    P = {"drugs": ["infliximab", "adalimumab"]}

    def test_still_on_infliximab(self):
        self.assertEqual(run("no_concurrent_drug", self.P, chart(meds=[med("Infliximab [Inflectra]", "2019-01-01", "active"), REQ])), NOT_MET)

    def test_stopped(self):
        self.assertEqual(run("no_concurrent_drug", self.P, chart(meds=[med("Infliximab [Inflectra]", "2019-01-01", "completed"), REQ])), MET)

    def test_empty_chart_is_missing(self):
        self.assertEqual(run("no_concurrent_drug", self.P, chart()), MISSING)


class HumanaBiologicsOnly(unittest.TestCase):
    """Humana's RA exclusion says 'other biologics'. Pills such as JAK inhibitors are not biologics,
    so they are not in Humana's list (they stay in UHC, Cigna and Blue Shield, whose wording names them)."""

    def humana_params(self, rid):
        import json
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "normalized", rid + ".json")
        if not os.path.exists(path):
            self.skipTest("sorted record not in normalized/")
        rec = json.load(open(path, encoding="utf-8"))
        out = []

        def walk(x):
            if x.get("node_type") == "criterion" and x["check"] == "no_concurrent_drug":
                out.append(x["params"])
            for c in x.get("children") or []:
                walk(c)
        for ind in rec["indications"]:
            if ind.get("disease") == "ra":
                for st in ind["criteria_sets"]:
                    walk(st["root"])
        return out[0]

    def test_pill_does_not_trigger_humana_exclusion(self):
        for rid in ("orencia__humana__medicare", "simponi_aria__humana__medicare"):
            p = self.humana_params(rid)
            c = chart(meds=[med("tofacitinib 5 MG Oral Tablet [Xeljanz]", "2019-01-01", "active"), REQ])
            self.assertEqual(run("no_concurrent_drug", p, c), MET, rid)

    def test_a_biologic_still_triggers_it(self):
        for rid in ("orencia__humana__medicare", "simponi_aria__humana__medicare"):
            p = self.humana_params(rid)
            c = chart(meds=[med("adalimumab 40 MG Injection [Humira]", "2019-01-01", "active"), REQ])
            self.assertEqual(run("no_concurrent_drug", p, c), NOT_MET, rid)

    def test_pill_still_triggers_it_for_uhc(self):
        p = self.humana_params("orencia__uhc__commercial")
        c = chart(meds=[med("tofacitinib 5 MG Oral Tablet [Xeljanz]", "2019-01-01", "active"), REQ])
        self.assertEqual(run("no_concurrent_drug", p, c), NOT_MET)


class Labs(unittest.TestCase):
    def test_ige_range(self):
        p = {"measure": "IGE_TOTAL", "op": "gte", "value": 30, "value_max": 1300, "timing": "baseline_before_as_of"}
        self.assertEqual(run("lab_threshold", p, chart(obs=[ob("19113-0", 108, "2019-12-01")])), MET)
        self.assertEqual(run("lab_threshold", p, chart(obs=[ob("19113-0", 20, "2019-12-01")])), NOT_MET)
        self.assertEqual(run("lab_threshold", p, chart(obs=[ob("19113-0", 1500, "2019-12-01")])), NOT_MET)
        self.assertEqual(run("lab_threshold", p, chart()), MISSING)

    def test_lab_after_request_not_used(self):
        p = {"measure": "FEV1_PCT", "op": "lt", "value": 80}
        self.assertEqual(run("lab_threshold", p, chart(obs=[ob("20152-5", 60, "2020-05-01")])), MISSING)

    def test_specific_ige_any_positive(self):
        p = {"measure": "IGE_SPECIFIC", "op": "gte", "value": 0.35}
        self.assertEqual(run("lab_threshold", p, chart(obs=[ob("6095-4", 0.1, "2019-01-01"), ob("6833-8", 2.0, "2019-01-01")])), MET)

    def test_bronchodilator_child_rule(self):
        p = {"op": "bd_reversibility", "min_pct_increase": 12, "min_ml_increase": 200, "ml_rule_waived_below_age": 12}
        o = [ob("20157-4", 1.0, "2019-12-01"), ob("20155-8", 1.15, "2019-12-01")]   # +15%, +150 mL
        self.assertEqual(run("lab_threshold", p, chart(birth="2010-01-01", obs=o)), MET)      # age 9
        self.assertEqual(run("lab_threshold", p, chart(birth="1990-01-01", obs=o)), NOT_MET)  # adult needs 200 mL


class Events(unittest.TestCase):
    def test_bursts_in_year(self):
        p = {"events": [{"kind": "medication", "drugs": ["prednisone"]}], "min_count": 2, "lookback_days": 365}
        two = chart(meds=[med("predniSONE 20 MG", "2019-05-01"), med("predniSONE 20 MG", "2019-09-01"), REQ])
        old = chart(meds=[med("predniSONE 20 MG", "2017-05-01"), med("predniSONE 20 MG", "2019-09-01"), REQ])
        self.assertEqual(run("event_count", p, two), MET)
        self.assertEqual(run("event_count", p, old), NOT_MET)

    def test_ed_visit(self):
        p = {"events": [{"kind": "encounter", "type": "ED"}], "min_count": 1, "lookback_days": 365}
        e = {"class": "EMER", "type_codes": [], "date": "2019-10-01", "ref": ref("Encounter")}
        self.assertEqual(run("event_count", p, chart(encs=[e])), MET)


class Procedure(unittest.TestCase):
    def test_prick(self):
        p = {"procedure": "SKIN_PRICK_TEST", "snomed": ["37968009"]}
        pr = {"snomed": "37968009", "display": "Prick test", "date": "2019-06-01", "ref": ref("Procedure")}
        # a skin test with no wheal size recorded is manual review, not a pass (vocab: skin_test_result_recorded = false)
        self.assertEqual(run("procedure", p, chart(procs=[pr])), UNCLEAR)
        self.assertEqual(run("procedure", p, chart()), MISSING)


class Dosing(unittest.TestCase):
    def test_policy_limit(self):
        p = {"drug": "omalizumab", "rule": "max_dose_and_interval", "max_dose_mg": 375, "min_interval_days": 14}
        ok = med("omalizumab 150 MG [Xolair]", "2020-01-01", "active", 300, 28)
        bad = med("omalizumab 150 MG [Xolair]", "2020-01-01", "active", 450, 14)
        self.assertEqual(run("dosing", p, chart(meds=[ok]), request=ok), MET)
        self.assertEqual(run("dosing", p, chart(meds=[bad]), request=bad), NOT_MET)

    def test_orencia_weight_band(self):
        p = {"drug": "abatacept", "rule": "orencia_iv_label"}
        r = med("abatacept 250 MG [Orencia]", "2020-01-01", "active", 750, 28)
        self.assertEqual(run("dosing", p, chart(meds=[r], obs=[ob("29463-7", 80, "2019-12-01")]), request=r), MET)
        self.assertEqual(run("dosing", p, chart(meds=[r], obs=[ob("29463-7", 55, "2019-12-01")]), request=r), NOT_MET)
        self.assertEqual(run("dosing", p, chart(meds=[r]), request=r), MISSING)


class CimziaFrequency(unittest.TestCase):
    """Cimzia: 400 mg at weeks 0/2/4, then 200 mg every 2 weeks OR 400 mg not more often than every 4 weeks
    (Cigna and Blue Shield PDFs; FDA label)."""
    P = {"drug": "certolizumab", "rule": "cimzia_label"}

    def adm(self, dates, dose=400):
        return [med("certolizumab pegol 200 MG Injection", d, "completed", dose, kind="administration") for d in dates]

    def go(self, dates, dose=400, load_dose=None):
        req = med("certolizumab pegol 200 MG Injection", "2020-01-01", "active", dose, 28)
        a = self.adm(dates, load_dose or dose)
        return run("dosing", self.P, chart(meds=[req] + a), request=req, as_of=dates[-1], phase="continuation")

    def test_400_every_4_weeks_after_loading_passes(self):
        self.assertEqual(self.go(["2020-01-01", "2020-01-15", "2020-01-29", "2020-02-26", "2020-03-25"]), MET)

    def test_400_every_2_weeks_after_loading_fails(self):
        self.assertEqual(self.go(["2020-01-01", "2020-01-15", "2020-01-29", "2020-02-12", "2020-02-26"]), NOT_MET)

    def test_200_every_2_weeks_after_loading_passes(self):
        req = med("certolizumab pegol 200 MG Injection", "2020-01-01", "active", 200, 14)
        a = self.adm(["2020-01-01", "2020-01-15", "2020-01-29"], 400) + self.adm(["2020-02-12", "2020-02-26"], 200)
        self.assertEqual(run("dosing", self.P, chart(meds=[req] + a), request=req, as_of="2020-02-26", phase="continuation"), MET)

    def test_loading_dose_of_200_fails(self):
        self.assertEqual(self.go(["2020-01-01", "2020-01-15", "2020-01-29", "2020-02-26"], 400, load_dose=200), NOT_MET)


class Response(unittest.TestCase):
    def test_cdai(self):
        p = {"measures": ["CDAI"]}
        good = chart(obs=[ob("75847-4", 30, "2019-12-01"), ob("75847-4", 15, "2020-06-01")])
        bad = chart(obs=[ob("75847-4", 30, "2019-12-01"), ob("75847-4", 25, "2020-06-01")])
        kw = dict(as_of="2020-06-01", phase="continuation")
        self.assertEqual(run("response", p, good, **kw), MET)
        self.assertEqual(run("response", p, bad, **kw), NOT_MET)   # dropped but still > 22
        self.assertEqual(run("response", p, chart(), **kw), MISSING)

    def test_act(self):
        p = {"measures": ["ACT"]}
        c = chart(obs=[ob("82668-5", 13, "2019-12-01"), ob("82668-5", 21, "2020-06-01")])
        self.assertEqual(run("response", p, c, as_of="2020-06-01", phase="continuation"), MET)

    def test_initial_has_no_response_yet(self):
        self.assertEqual(run("response", {"measures": ["CDAI"]}, chart()), MISSING)


class AttestationOther(unittest.TestCase):
    def test_always_missing(self):
        self.assertEqual(CHECKS["attestation"]({}, chart(), ctx())["reason_code"], "ATTESTATION_REQUIRED")
        self.assertEqual(run("other", {}, chart()), MISSING)


# ---------------------------------------------------------------- 13 Dec 2026: values from sources, manual review
def run2(check, params, c, text="", **kw):
    """Like run(), but passes the policy sentence the way the engine does."""
    x = ctx(**kw)
    x["leaf_text"] = text
    return CHECKS[check](params, c, x)


BSC = {"drugs": ["fluticasone", "fluticasone_salmeterol", "montelukast"], "drug_classes": ["ICS", "LABA", "LTRA"],
       "min_count": 1, "min_days": 90, "at_max_dose": True}
BSC_TEXT = "Asthma symptoms remain uncontrolled despite 3 months of treatment with a high-dose inhaled corticosteroid in combination with LABA or LTRA"


class HighDoseSteroid(unittest.TestCase):
    def test_advair_500_is_high(self):
        c = chart(meds=[med("Advair 500/50", "2019-06-01", rx="896229")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], MET)

    def test_advair_250_is_not_high(self):
        c = chart(meds=[med("Advair 250/50", "2019-06-01", rx="896209")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], NOT_MET)

    def test_montelukast_alone_is_not_enough(self):
        c = chart(meds=[med("montelukast 10 MG", "2019-06-01", rx="200224")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], NOT_MET)

    def test_too_short(self):
        c = chart(meds=[med("Advair 500/50", "2019-11-01", rx="896229")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], NOT_MET)

    def test_product_whose_name_also_matches_plain_fluticasone(self):
        d = "60 ACTUAT Fluticasone propionate 0.25 MG/ACTUAT / salmeterol 0.05 MG/ACTUAT Dry Powder Inhaler"
        c = chart(meds=[med(d, "2019-06-01", rx="896209")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], NOT_MET)

    def test_flovent_44_has_no_dose_so_manual_review(self):
        c = chart(meds=[med("120 ACTUAT fluticasone propionate 0.044 MG/ACTUAT Inhaler [Flovent]", "2019-06-01", rx="895996")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], UNCLEAR)

    def test_unknown_product_is_manual_review(self):
        c = chart(meds=[med("Flovent HFA", "2019-06-01", rx="999999")])
        self.assertEqual(run2("prior_therapy", BSC, c, BSC_TEXT, start="2020-01-01")["result"], UNCLEAR)

    def test_humana_uses_the_number_in_the_policy(self):
        p = dict(BSC, drug_classes=["ICS", "LABA"], min_days=None)
        t = "Unable to achieve adequate control while on maximum tolerated inhaled corticosteroid (e.g., mometasone >400mcg daily, fluticasone >440mcg daily)"
        c = chart(meds=[med("Advair 250/50", "2019-06-01", rx="896209")])
        r = run2("prior_therapy", p, c, t, start="2020-01-01")
        self.assertEqual(r["result"], MET)
        self.assertTrue(any("440" in n for n in r["notes"]))


class RaUnchanged(unittest.TestCase):
    def test_ra_leaf_with_at_max_dose_but_no_steroid_inhaler_is_not_sent_down_the_asthma_path(self):
        p = {"drugs": ["adalimumab"], "min_count": 1, "min_days": 30, "at_max_dose": True}
        c = chart(meds=[med("adalimumab 40 MG", "2019-06-01", dose=40, period=14)])
        self.assertEqual(run2("prior_therapy", p, c, "Tried a TNF inhibitor at the maximum dose", start="2020-01-01")["result"], MET)


class ManualReview(unittest.TestCase):
    def test_consultation_wording(self):
        p = {"specialties": ["allergist"], "nucc": ["207K00000X"]}
        c = chart(pracs={"dr1": ["208D00000X"]})
        self.assertEqual(run2("prescriber_specialty", p, c, "prescribed by or in consultation with an allergist")["result"], UNCLEAR)
        self.assertEqual(run2("prescriber_specialty", p, c, "prescribed by an allergist")["result"], NOT_MET)

    def test_prescriber_determined_response(self):
        c = chart(obs=[ob("82668-5", 13, "2019-12-01"), ob("82668-5", 22, "2020-06-01")])
        r = run2("response", {"measures": ["ACT"]}, c, "Patient has responded as determined by the prescriber", as_of="2020-06-01", phase="continuation")
        self.assertEqual(r["result"], UNCLEAR)

    def test_act_improved_by_3_counts_for_blue_shield_but_20_alone_does_not_for_uhc(self):
        c = chart(obs=[ob("82668-5", 12, "2019-12-01"), ob("82668-5", 16, "2020-06-01")])
        r = run2("response", {"measures": ["ACT"]}, c, "Asthma symptoms have improved and/or controlled", as_of="2020-06-01", phase="continuation")
        self.assertEqual(r["result"], MET)
        c2 = chart(obs=[ob("82668-5", 21, "2019-12-01"), ob("82668-5", 22, "2020-06-01")])
        uhc = "Reduction in severity or frequency of asthma-related symptoms"
        self.assertEqual(run2("response", {"measures": ["ACT"]}, c2, uhc, as_of="2020-06-01", phase="continuation")["result"], NOT_MET)
        bsc = "Asthma symptoms have improved and/or controlled"
        self.assertEqual(run2("response", {"measures": ["ACT"]}, c2, bsc, as_of="2020-06-01", phase="continuation")["result"], MET)

    def test_uhc_airflow_grey_zone(self):
        p = {"measure": "FEV1_FVC", "loinc": ["19926-5"], "op": "lt", "value": 80, "unit": "%"}
        t = "Airflow limitation (FEV1 less than 80% predicted in the face of reduced FEV1/FVC defined as less than the lower limit of normal)"
        for ratio, want in ((70, MET), (77, UNCLEAR), (82, NOT_MET)):
            c = chart(obs=[ob("20152-5", 60, "2019-12-01"), ob("19926-5", ratio, "2019-12-01")])
            self.assertEqual(run2("lab_threshold", p, c, t)["result"], want, ratio)

    def test_burst_length_unknown(self):
        p = {"events": [{"kind": "medication", "drugs": ["prednisone"]}], "min_count": 2, "lookback_days": 365, "min_duration_days": 3}
        a, b = med("prednisone 20 MG", "2019-08-01"), med("prednisone 20 MG", "2019-10-01")
        self.assertEqual(run2("event_count", p, chart(meds=[a, b]))["result"], UNCLEAR)
        a["course_days"], b["course_days"] = 5, 5
        self.assertEqual(run2("event_count", p, chart(meds=[a, b]))["result"], MET)
        a["course_days"], b["course_days"] = 1, 1
        self.assertEqual(run2("event_count", p, chart(meds=[a, b]))["result"], NOT_MET)

    def test_any_group_keeps_manual_review_visible(self):
        self.assertEqual(roll_up("ANY", [UNCLEAR, MISSING]), UNCLEAR)
        self.assertEqual(roll_up("ANY", [MET, UNCLEAR, MISSING]), MET)

    def test_xolair_table_row_500_to_600(self):
        from matcher.checks import xolair_table
        self.assertEqual(xolair_table(558, 38.5), (300, 2))
        self.assertEqual(xolair_table(558, 65), (375, 2))
        self.assertIsNone(xolair_table(558, 80))


class RaRenewalSeverity(unittest.TestCase):
    """Humana RA: no renewal criteria in the PDF, so 'moderately to severely active' at a renewal is manual review."""
    P = {"icd10_prefixes": ["M05", "M06"], "snomed": [], "min_duration_days": None,
         "severity_rule": {"type": "lab", "measure": "CDAI", "op": "gt", "value": 10}}

    def _chart(self):
        return chart(conditions=[cond("M06.9", "2010-01-01")], obs=[ob("75847-4", 25, "2019-12-20"), ob("75847-4", 6, "2020-08-01")])

    def test_initial_uses_cdai_before_request(self):
        self.assertEqual(run("diagnosis", self.P, self._chart(), as_of="2020-01-01", phase="initial"), MET)

    def test_renewal_is_manual_review_even_when_cdai_fell(self):
        self.assertEqual(run("diagnosis", self.P, self._chart(), as_of="2020-08-01", phase="continuation"), UNCLEAR)

    def test_asthma_style_severity_unchanged_at_renewal(self):
        p = {"icd10_prefixes": ["J45"], "snomed": [], "severity_rule": {"type": "icd10", "icd10_prefixes": ["J45.4", "J45.5"]}}
        c = chart(conditions=[cond("J45.50", "2015-01-01")])
        self.assertEqual(run("diagnosis", p, c, as_of="2020-08-01", phase="continuation"), MET)


if __name__ == "__main__":
    unittest.main()