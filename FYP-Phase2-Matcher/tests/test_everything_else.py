"""Everything the other test files do not cover. Run once, from the sakina_matcher folder:

    python -m unittest discover tests

What is in here, in plain words
  1. Response rules      : ACT +3, CDAI <= 22, fewer steroid bursts, FEV1 up, 'as determined by the prescriber' = manual review.
  2. Intolerance         : a recorded allergy/intolerance to a drug counts where the policy says so.
  3. Skin test, attestation, 'other' conditions : always manual review / missing, never a guess.
  4. FULL-RECORD tests   : for EVERY rule record and BOTH phases we build a made-up patient who meets every criterion the
                           matcher can read, check the answer is 'pass', then break ONE requirement at a time and check the
                           answer is no longer 'pass'. This tests the AND/OR structure of the real records.
  5. Humana Part B / Part D routes, the date the matcher judges 'as of', payer names -> rule record, chart reader on tiny
     FHIR files, and that every note tag used in the code exists in vocab.json.
No patient files, no API, no internet.
"""
import glob
import json
import warnings
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from matcher.checks import CHECKS, MET, NOT_MET, MISSING, UNCLEAR, NA  # noqa: E402
from matcher.engine import evaluate as engine_evaluate, eval_node, leaves as tree_leaves, pick_record, not_covered_reason, roll_up  # noqa: E402
from matcher.chart_reader_synthea import read_chart, load_practitioners  # noqa: E402
from test_boundaries import (chart, cond, med, ob, ref, back, V, LEAVES, of, evaluate, REQUESTED, ctx,  # noqa: E402
                             weight, START)

warnings.simplefilter("ignore", ResourceWarning)
NORM = os.path.join(ROOT, "normalized")
HAVE = bool(LEAVES)


# ====================================================================== 1. response rules
@unittest.skipUnless(HAVE, "no sorted records in normalized/")
class ResponseRules(unittest.TestCase):
    T0, ASOF = "2020-01-01", "2020-07-01"          # request date, renewal date

    def leaves_with(self, measure, prescriber=False):
        return [l for l in of("response") if l["params"].get("measures") == [measure]
                and (("as determined by the prescriber" in l["text"].lower()) == prescriber)]

    def run_l(self, l, c):
        return evaluate(l, c, phase="continuation", as_of=self.ASOF, start=self.T0)

    def obs_pair(self, measure, before, after):
        loinc = V.loinc(measure)[0]
        return [ob(loinc, before, "2019-12-01"), ob(loinc, after, "2020-06-01")] if before is not None else [ob(loinc, after, "2020-06-01")]

    def test_cdai_must_fall_and_end_at_or_below_22(self):
        rows = self.leaves_with("CDAI")
        self.assertTrue(rows)
        for l in rows:
            with self.subTest(l["key"]):
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("CDAI", 30, 22))), MET, "falls and ends exactly at 22")
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("CDAI", 30, 22.1))), NOT_MET, "ends just above 22")
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("CDAI", 30, 30))), NOT_MET, "no change")
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("CDAI", 15, 20))), NOT_MET, "got worse")
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("CDAI", None, 10))), MISSING, "no baseline score")
                self.assertEqual(self.run_l(l, chart(obs=[ob("75847-4", 30, "2019-12-01")])), MISSING, "no score after the start")

    def test_act_improvement_and_controlled(self):
        for l in self.leaves_with("ACT"):
            controlled = "controlled" in l["text"].lower()
            with self.subTest(l["key"], controlled_counts=controlled):
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", 12, 15))), MET, "up by exactly 3")
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", 12, 14))), NOT_MET, "up by 2 only")
                self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", 12, 10))), NOT_MET, "worse")
                if controlled:
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", 19, 20))), MET, "ends at 20 = well controlled")
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", 20, 20))), MET, "already controlled and stays controlled")
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", None, 20))), MET, "no baseline, but controlled")
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", None, 19))), NOT_MET)
                else:
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", 19, 20))), NOT_MET, "policy only asks for a reduction in symptoms (+3)")
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair("ACT", None, 24))), MISSING, "no baseline: cannot show improvement")

    def test_other_scores_must_move_the_right_way(self):
        for measure, better in (("FEV1_PCT", "higher"), ("ACT_RESCUE", "higher")):
            for l in self.leaves_with(measure):
                up, down = (80, 70) if better == "higher" else (70, 80)
                with self.subTest(l["key"], measure=measure):
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair(measure, 70, 80))), MET)
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair(measure, 70, 70))), NOT_MET, "no change")
                    self.assertEqual(self.run_l(l, chart(obs=self.obs_pair(measure, 80, 70))), NOT_MET, "worse")

    def steroid(self, day):
        return med("predniSONE 20 MG", day, "completed")

    def test_exacerbations_must_go_down(self):
        rows = self.leaves_with("EXACERBATIONS")
        self.assertTrue(rows)
        for l in rows:
            before = lambda n: [self.steroid(back(self.T0, 20 + 10 * i)) for i in range(n)]
            after = lambda n: [self.steroid(back(self.ASOF, 20 + 10 * i)) for i in range(n)]
            with self.subTest(l["key"]):
                self.assertEqual(self.run_l(l, chart(meds=before(2) + after(1))), MET, "2 before, 1 after")
                self.assertEqual(self.run_l(l, chart(meds=before(2) + after(2))), NOT_MET, "same number")
                self.assertEqual(self.run_l(l, chart(meds=before(1) + after(3))), NOT_MET, "more after")
                self.assertEqual(self.run_l(l, chart(meds=before(0) + after(0) + [med("albuterol", "2019-01-01")])), NOT_MET, "none before, none after: no reduction")

    def test_nothing_to_judge_before_any_time_on_the_drug(self):
        for l in of("response"):
            with self.subTest(l["key"]):
                x = ctx(l["rid"], l["text"], "continuation", as_of=self.T0, start=self.T0)
                c = chart(obs=[ob("75847-4", 30, "2019-12-01")])
                c["medications"] = [x["request"]]
                self.assertEqual(CHECKS["response"](l["params"], c, x)["result"], MISSING, "renewal date is the request date")

    def test_prescriber_decides_means_manual_review_never_pass(self):
        rows = [l for l in of("response") if "as determined by the prescriber" in l["text"].lower()]
        self.assertTrue(rows)
        for l in rows:
            m = l["params"]["measures"][0]
            good = {"ACT": lambda: self.obs_pair("ACT", 12, 22), "EXACERBATIONS": lambda: [], "CDAI": lambda: self.obs_pair("CDAI", 30, 10)}.get(m, lambda: self.obs_pair(m, 70, 80))()
            meds = [self.steroid("2019-11-01"), self.steroid("2019-10-01")] if m == "EXACERBATIONS" else []
            with self.subTest(l["key"]):
                self.assertEqual(self.run_l(l, chart(obs=good, meds=meds)), UNCLEAR, "even with clear improvement")
                self.assertEqual(self.run_l(l, chart()), UNCLEAR, "no scores at all: still manual review, never fail or pass")


# ====================================================================== 2. intolerance
@unittest.skipUnless(HAVE, "no sorted records in normalized/")
class Intolerance(unittest.TestCase):
    @staticmethod
    def allergy(name):
        return {"codes": [{"system": "x", "code": "0", "display": name}], "date": "2018-01-01", "ref": ref("AllergyIntolerance")}

    def test_recorded_intolerance_counts_where_the_policy_says_so(self):
        rows = [l for l in of("prior_therapy") if l["params"].get("intolerance_counts") and l["params"].get("drugs")]
        for l in rows:
            p = l["params"]
            ing = p["drugs"][0]
            name = (V.drugs.get(ing, {}).get("names") or [ing])[0]
            with self.subTest(l["key"], drug=ing):
                self.assertEqual(evaluate(l, chart(allergies=[self.allergy(name)])), MET if (p.get("min_count") or 1) == 1 else NOT_MET)
                self.assertEqual(evaluate(l, chart(allergies=[self.allergy("penicillin")])), NOT_MET, "allergy to something else")

    def test_policies_without_intolerance_wording_ignore_allergies(self):
        rows = [l for l in of("prior_therapy") if not l["params"].get("intolerance_counts") and l["params"].get("drugs")
                and not any(i in V.v["classes"]["ICS"] for i in l["params"]["drugs"])]
        for l in rows:
            ing = l["params"]["drugs"][0]
            name = (V.drugs.get(ing, {}).get("names") or [ing])[0]
            with self.subTest(l["key"]):
                self.assertNotEqual(evaluate(l, chart(allergies=[self.allergy(name)])), MET)

    def test_waiver_if_intolerant(self):
        for l in [x for x in of("current_therapy") if x["params"].get("waiver_if_intolerant")]:
            ing = l["params"]["drugs"][0]
            name = (V.drugs.get(ing, {}).get("names") or [ing])[0]
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(allergies=[self.allergy(name)])), MET)


# ====================================================================== 3. skin test / attestation / other
@unittest.skipUnless(HAVE, "no sorted records in normalized/")
class NeverGuessed(unittest.TestCase):
    def test_skin_test_is_manual_review_not_pass(self):
        rows = of("procedure")
        self.assertTrue(rows)
        for l in rows:
            pr = {"snomed": l["params"]["snomed"][0], "display": "Prick test", "date": "2019-06-01", "ref": ref("Procedure")}
            wrong = dict(pr, snomed="1")
            late = dict(pr, date="2020-06-01")
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(procs=[pr])), UNCLEAR, "done, but no wheal size recorded")
                self.assertEqual(evaluate(l, chart()), MISSING)
                self.assertEqual(evaluate(l, chart(procs=[wrong])), MISSING, "a different procedure")
                self.assertEqual(evaluate(l, chart(procs=[late])), MISSING, "done after the request")

    def test_attestation_is_never_in_a_chart(self):
        for l in of("attestation"):
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart()), MISSING)

    def test_other_conditions_are_never_read_from_a_chart(self):
        for l in of("other"):
            with self.subTest(l["key"]):
                self.assertEqual(evaluate(l, chart(conditions=[cond("J45.50")], meds=[med("prednisone 10 MG", "2019-01-01", "active")])), MISSING)

    def test_waived_lines_are_not_requirements(self):
        for l in [x for x in LEAVES if (x["applies_when"] or {}).get("never")]:
            node = {"node_type": "criterion", "key": l["key"], "criterion_id": "c", "text": l["text"], "check": l["check"],
                    "params": l["params"], "applies_when": l["applies_when"]}
            with self.subTest(l["key"]):
                self.assertEqual(eval_node(node, chart(), ctx(l["rid"]))["result"], NA)


# ====================================================================== 4. FULL-RECORD tests
R_DATE, FU_DATE, PRE_DATE = "2019-06-01", "2020-06-01", "2019-05-01"     # request, follow-up visit, baseline visit
HUMANA_DIAG_TEXT = "diagnosis"


def load_records():
    out = {}
    for f in sorted(glob.glob(os.path.join(NORM, "*__*.json"))):
        with open(f, encoding="utf-8") as fh:
            out[os.path.basename(f)[:-5]] = (f, json.load(fh))
    return out


RECORDS = load_records()


def sets_to_test():
    """(record_id, record, indication, criteria_set) for each in-scope set, one per indication and phase."""
    out = []
    for rid, (path, rec) in RECORDS.items():
        for ind in rec.get("indications", []):
            if not ind.get("disease"):
                continue
            for phase in ("initial", "continuation"):
                sets = [s for s in ind["criteria_sets"] if s.get("in_scope") and s.get("therapy_phase") == phase]
                mn = [s for s in sets if s["tier"] == "medically_necessary"]
                if mn or sets:
                    out.append((rid, rec, ind, (mn or sets)[0], phase, path))
    return out


SETS = sets_to_test()


def leaf_nodes(root, path=()):
    """All criteria with the list of ancestor operators (to know which ones are hard requirements)."""
    if root.get("node_type") == "criterion":
        return [(root, path)]
    out = []
    for c in root.get("children") or []:
        out += leaf_nodes(c, path + (root["operator"],))
    return out


def good_bad(l, rid, phase):
    """What a chart needs so this criterion is Met (good) and what makes it fail (bad).
    Each is a dict of single values and lists; shared things (like the weight) are merged by the builder."""
    p, chk, text = l["params"], l["check"], l["text"].lower()
    g, b = {}, {}
    if chk == "age":
        b["birth"] = "2018-01-01"
    elif chk == "diagnosis":
        sr = p.get("severity_rule") or {}
        pref = p.get("icd10_prefixes") or []
        code = (sr["icd10_prefixes"][0] + "0") if sr.get("type") == "icd10" else (pref[0] + (".9" if len(pref[0]) == 3 else "0"))
        g["conds"] = [code]
        if sr.get("type") == "lab":
            g["obs"] = [("75847-4", 30, PRE_DATE)]
    elif chk == "prescriber_specialty":
        g["pracs"] = [(p.get("nucc") or ["207RR0500X"])[0]]
        b["pracs"] = ["208D00000X"]
    elif chk == "prior_therapy":
        ics = any(i in V.v["classes"]["ICS"] for i in p.get("drugs") or [])
        if ics and ("maximally" in text or "high-dose" in text or "medium- or high" in text or p.get("at_max_dose")) and not V.max_dose_mg_week((p.get("drugs") or [""])[0]):
            g["meds"] = [("Advair 500/50", back(R_DATE, 400), "active", None, "896229")]
        elif p.get("drugs"):
            need_n = p.get("min_count") or 1
            names = p.get("products") or None
            g["meds"] = []
            for ing in p["drugs"][:need_n]:
                nm = (names or V.drugs.get(ing, {}).get("names") or [ing])[0] if (names or True) else ing
                dose = V.max_dose_mg_week(ing) if p.get("at_max_dose") else None
                g["meds"].append((nm + " 100 MG", back(R_DATE, (p.get("min_days") or 0) + 300), "completed", dose, None))
    elif chk == "current_therapy":
        if p.get("before_request_only"):
            pass                                      # the request itself (and its doses) are the evidence
        elif p.get("drugs"):
            ing = p["drugs"][0]
            nm = (V.drugs.get(ing, {}).get("names") or [ing])[0]
            if ing in V.v["classes"]["ICS"]:
                g["meds"] = [("Advair 500/50", back(R_DATE, 400), "active", None, "896229")]
            else:
                g["meds"] = [(nm + " 100 MG", back(R_DATE, 400), "active", None, None)]
    elif chk == "no_concurrent_drug":
        for ing in p.get("drugs") or []:
            if not V.med_matches(medreq(rid), ing):
                nm = (V.drugs.get(ing, {}).get("names") or [ing])[0]
                b["meds"] = [(nm + " 100 MG", back(R_DATE, 100), "active", None, None)]
                break
    elif chk == "lab_threshold":
        meas = p.get("measure")
        if p.get("op") == "bd_reversibility":
            g["obs"] = [("20157-4", 2.0, PRE_DATE), ("20155-8", 2.5, PRE_DATE)]
        elif V.measures.get(meas, {}).get("positive_at_or_above") is not None:
            g["obs"] = [(V.loinc(meas)[0], 2.0, PRE_DATE)]
        elif meas == "FEV1_FVC" and "lower limit of normal" in text:
            g["obs"] = [("19926-5", 70, PRE_DATE), ("20152-5", 70, PRE_DATE)]
        elif p.get("value") is not None:
            v, op = p["value"], p["op"]
            val = 150 if meas == "IGE_TOTAL" else {"lt": v - 10, "lte": v, "gt": v + 10, "gte": v}[op]
            g["obs"] = [((p.get("loinc") or V.loinc(meas))[0], val, PRE_DATE)]
    elif chk == "event_count":
        e0 = (p.get("events") or [{}])[0]
        n = p.get("min_count") or 1
        if e0.get("kind") == "medication":
            g["meds"] = [("predniSONE 20 MG", back(R_DATE, 20 + 10 * i), "completed", None, None, p.get("min_duration_days") or 5) for i in range(n)]
        elif e0.get("kind") == "encounter":
            g["encs"] = [(V.v["encounters"][e0["type"]]["class"][0], back(R_DATE, 30 + i)) for i in range(n)]
    elif chk == "dosing":
        rule = p.get("rule")
        spec = {"cimzia_label": dict(dose=200, period=14, w=None, adm=[0, 14, 28, 42, 56], first=400, later=200),
                "orencia_iv_label": dict(dose=750, period=28, w=70, adm=[0, 14, 28, 56, 84], first=750, later=750),
                "simponi_aria_label": dict(dose=140, period=56, w=70, adm=[0, 28, 84, 140], first=140, later=140),
                "xolair_asthma_table": dict(dose=300, period=28, w=70, adm=[], first=None, later=None, ige=150),
                "tezspire_label": dict(dose=210, period=28, w=None, adm=[], first=None, later=None),
                "max_dose_and_interval": dict(dose=min(p.get("max_dose_mg") or 100, 210 if "tezepelumab" == p.get("drug") else 300),
                                              period=max(p.get("min_interval_days") or 28, 28), w=None, adm=[], first=None, later=None)}[rule]
        g["req"] = (spec["dose"], spec["period"])
        if spec["w"]:
            g["obs"] = [("29463-7", spec["w"], PRE_DATE)]
        if spec.get("ige"):
            g["obs"] = g.get("obs", []) + [("19113-0", spec["ige"], PRE_DATE)]
        g["adm"] = [(back_to(R_DATE, o), spec["first"] if i < 3 else spec["later"]) for i, o in enumerate(spec["adm"])]
        b["req"] = (9999, spec["period"])
    elif chk == "response":
        ms = p.get("measures") or []
        g["obs"], g["meds"] = [], []
        for m in ms:
            if m == "CDAI":
                g["obs"] += [("75847-4", 30, PRE_DATE), ("75847-4", 15, FU_DATE)]
            elif m == "ACT":
                g["obs"] += [("82668-5", 12, PRE_DATE), ("82668-5", 22, FU_DATE)]
            elif m == "ACT_RESCUE":
                g["obs"] += [("82672-7", 2, PRE_DATE), ("82672-7", 4, FU_DATE)]
            elif m == "FEV1_PCT":
                g["obs"] += [("20152-5", 70, PRE_DATE), ("20152-5", 85, FU_DATE)]
            elif m == "EXACERBATIONS":
                g["meds"] += [("predniSONE 20 MG", back(R_DATE, 30), "completed", None, None, 5)]
    return g, b


def back_to(day, n):
    from datetime import date, timedelta
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def medreq(rid):
    return med(REQUESTED[rid.split("__")[0]], R_DATE, "active")


def merge(parts):
    out = {"conds": [], "obs": [], "meds": [], "encs": [], "adm": []}
    for d in parts:
        for k in ("conds", "obs", "meds", "encs", "adm"):
            out[k] += d.get(k, [])
        for k in ("birth", "pracs", "req"):
            if k in d:
                out[k] = d[k]
    return out


def assemble(rid, frag):
    """Turn the merged fragments into a chart that engine.evaluate can read."""
    seen, obs = set(), []
    for loinc, val, day in frag["obs"]:
        if (loinc, val, day) not in seen:
            seen.add((loinc, val, day))
            obs.append(ob(loinc, val, day))
    obs.append(ob("8867-4", 70, FU_DATE))                        # heart rate: a follow-up visit exists, so renewals have a date (used by no rule)
    dose, period = frag.get("req", (None, None))
    request = med(REQUESTED[rid.split("__")[0]], R_DATE, "active", dose, 28, period=period)
    meds = [request]
    seen_m = set()
    for m in frag["meds"]:
        key = tuple(m[:5])
        if key in seen_m:
            continue
        seen_m.add(key)
        meds.append(med(m[0], m[1], m[2], m[3], course=(m[5] if len(m) > 5 else None), rx=m[4]))
    for day, d in sorted(set(frag["adm"])):
        meds.append(med(REQUESTED[rid.split("__")[0]], day, "completed", d, kind="administration"))
    encs = [{"class": c, "type_codes": [], "date": d, "ref": ref("Encounter")} for c, d in frag["encs"]]
    c = chart(birth=frag.get("birth", "1980-01-01"), conditions=[cond(x) for x in frag["conds"]], meds=meds, obs=obs, encs=encs,
              pracs={"dr1": frag["pracs"]} if "pracs" in frag else {})
    for m in c["medications"]:
        m["requester"] = "dr1" if m["kind"] == "request" else None
    return c


BASE_DX = {"ra": "M06.9", "asthma": "J45.50"}


def base_dx(rid):
    rec = RECORDS[rid][1]
    ds = {i.get("disease") for i in rec["indications"] if i.get("disease")}
    return {"conds": [BASE_DX[d] for d in ds if d in BASE_DX]}


def build(rid, cset, broken=()):
    frags = [base_dx(rid)]
    for l, _ in leaf_nodes(cset["root"]):
        leaf = {"params": l["params"] or {}, "check": l["check"], "text": l["text"]}
        if (l.get("applies_when") or {}).get("never"):
            continue
        g, b = good_bad(leaf, rid, None)
        frags.append(g)
    for l, _ in leaf_nodes(cset["root"]):
        if l["key"] in broken:
            leaf = {"params": l["params"] or {}, "check": l["check"], "text": l["text"]}
            frags.append(good_bad(leaf, rid, None)[1])
    # a broken leaf with no 'bad' recipe is broken by removing what it contributed
    return assemble(rid, merge(frags))


def build_without(rid, cset, removed):
    """Chart built from every leaf EXCEPT the ones in `removed` (their evidence is simply not there)."""
    frags = [base_dx(rid)]
    for l, _ in leaf_nodes(cset["root"]):
        if l["key"] in removed or (l.get("applies_when") or {}).get("never"):
            continue
        frags.append(good_bad({"params": l["params"] or {}, "check": l["check"], "text": l["text"]}, rid, None)[0])
    return assemble(rid, merge(frags))


def run_full(rid, rec, path, c, phase):
    return engine_evaluate(rec, c, V, phase, None, path)


BASELINES, SKIPPED = [], []
for (_rid, _rec, _ind, _set, _phase, _path) in SETS:
    try:
        _res = run_full(_rid, _rec, _path, build(_rid, _set), _phase)
        if _res["indication_id"] == _ind["indication_id"] and _res["decision"] == "pass":
            BASELINES.append((_rid, _rec, _ind, _set, _phase, _path))
        else:
            SKIPPED.append((_rid, _phase, _res["decision"], [o["text"][:60] for o in _res["outstanding"]][:3]))
    except Exception as _e:   # noqa
        SKIPPED.append((_rid, _phase, f"error {type(_e).__name__}: {_e}", []))


@unittest.skipUnless(HAVE and SETS, "no sorted records in normalized/")
class FullRecords(unittest.TestCase):
    def test_a_made_up_patient_meeting_everything_readable_passes_for_most_records(self):
        print(f"\nFULL-RECORD BASELINES: {len(BASELINES)} of {len(SETS)} record/phase sets can be built to 'pass'.")
        for s in SKIPPED:
            print(f"   not buildable to pass: {s[0]} {s[1]}: {s[2]}  blocked by {s[3]}")
        self.assertGreaterEqual(len(BASELINES), int(0.6 * len(SETS)), "the made-up passing patient no longer passes: matcher or builder broke")
        for s in SKIPPED:
            self.assertEqual(s[2], "manual review", f"{s[0]} {s[1]} should only fail to reach 'pass' by design (manual review): {s}")

    def test_no_criterion_crashes_on_any_built_chart(self):
        for rid, rec, ind, cset, phase, path in BASELINES:
            res = run_full(rid, rec, path, build(rid, cset), phase)
            for l in tree_leaves(res["tree"]):
                with self.subTest(rid=rid, phase=phase, crit=l["criterion_id"]):
                    self.assertFalse(l["reason_text"].startswith("could not evaluate"), l["reason_text"])

    def test_breaking_any_single_hard_requirement_stops_the_pass(self):
        tested = skipped_shared = 0
        for rid, rec, ind, cset, phase, path in BASELINES:
            for l, anc in leaf_nodes(cset["root"]):
                if "ANY" in anc or (l.get("applies_when") or {}).get("never") or l["check"] in ("attestation", "other", "procedure"):
                    continue
                leaf = {"params": l["params"] or {}, "check": l["check"], "text": l["text"]}
                g, b = good_bad(leaf, rid, phase)
                if not b and not g:
                    continue                         # nothing in the chart to remove (e.g. the request itself is the evidence)
                chart_broken = build(rid, cset, broken=(l["key"],)) if b else build_without(rid, cset, (l["key"],))
                if l["check"] == "diagnosis":
                    chart_broken["conditions"] = []   # the policy's disease is not on the chart at all
                try:
                    res = run_full(rid, rec, path, chart_broken, phase)
                except ValueError:
                    tested += 1                      # no diagnosis, so the engine refuses to pick a criteria set: not a pass
                    continue
                mine = [x for x in tree_leaves(res["tree"]) if x["key"] == l["key"]][0]
                if mine["result"] == MET:
                    skipped_shared += 1              # another line of the same record supplies the same evidence (e.g. IgE, methotrexate)
                    continue
                with self.subTest(rid=rid, phase=phase, broke=l["criterion_id"]):
                    self.assertNotEqual(res["decision"], "pass", "this requirement is hard, so removing it must stop the pass")
                tested += 1
        print(f"\nHARD-REQUIREMENT BREAKS TESTED: {tested} (plus {skipped_shared} where another line of the same record supplies the same evidence)")
        self.assertGreater(tested, 100)

    def test_breaking_every_alternative_of_an_any_group_stops_the_pass(self):
        tested = shared = 0
        for rid, rec, ind, cset, phase, path in BASELINES:
            def walk(n, hard):
                nonlocal tested, shared
                if n.get("node_type") == "criterion":
                    return
                if n["operator"] == "ANY" and hard:
                    ls = [x for x, _ in leaf_nodes(n) if not (x.get("applies_when") or {}).get("never")]
                    if ls and all(x["check"] not in ("attestation", "other", "procedure") for x in ls):
                        res = run_full(rid, rec, path, build_without(rid, cset, {x["key"] for x in ls}), phase)
                        keys = {x["key"] for x in ls}
                        if any(x["result"] == MET for x in tree_leaves(res["tree"]) if x["key"] in keys):
                            shared += 1               # another line of the record (e.g. the dose schedule) supplies the same weight/dose
                        else:
                            with self.subTest(rid=rid, phase=phase, group=n.get("label", "")[:50]):
                                self.assertNotEqual(res["decision"], "pass", "no alternative left, so it must not pass")
                            tested += 1
                for c in n.get("children") or []:
                    walk(c, hard and n["operator"] != "ANY")
            walk(cset["root"], True)
        print(f"\nANY-GROUP BREAKS TESTED: {tested} (plus {shared} where another line supplies the same evidence)")
        self.assertGreater(tested, 3)

    def test_a_chart_with_only_the_diagnosis_never_passes(self):
        for rid, rec, ind, cset, phase, path in BASELINES:
            frags = [base_dx(rid)] + [good_bad({"params": l["params"] or {}, "check": l["check"], "text": l["text"]}, rid, None)[0]
                                      for l, _ in leaf_nodes(cset["root"]) if l["check"] == "diagnosis"]
            res = run_full(rid, rec, path, assemble(rid, merge(frags)), phase)
            with self.subTest(rid=rid, phase=phase):
                self.assertNotEqual(res["decision"], "pass")

    def test_same_chart_same_answer(self):
        for rid, rec, ind, cset, phase, path in BASELINES[:12]:
            a = run_full(rid, rec, path, build(rid, cset), phase)
            b = run_full(rid, rec, path, build(rid, cset), phase)
            for k in ("decision", "root_result", "root_result_if_attested", "counts", "as_of"):
                self.assertEqual(a[k], b[k], (rid, phase, k))


# ====================================================================== 5. Humana Part B / Part D, decisions, dates
def humana_set(drug):
    rid = f"{drug}__humana__medicare"
    for r, rec, ind, cset, phase, path in SETS:
        if r == rid and phase == "initial":
            return rid, rec, cset, path
    return None


@unittest.skipUnless(HAVE, "no sorted records in normalized/")
class HumanaRoutes(unittest.TestCase):
    """Humana has a Part B route (infliximab products / Simponi Aria) and a Part D route (two of Humira, Enbrel, Rinvoq)."""

    def decision(self, drug, prior_meds):
        rid, rec, cset, path = humana_set(drug)
        keep = [l for l, _ in leaf_nodes(cset["root"]) if l["check"] != "prior_therapy"]
        frags = [base_dx(rid)] + [good_bad({"params": l["params"] or {}, "check": l["check"], "text": l["text"]}, rid, None)[0] for l in keep]
        frags.append({"meds": [(n, back(R_DATE, 400), "completed", None, None) for n in prior_meds]})
        return run_full(rid, rec, path, assemble(rid, merge(frags)), "initial")["decision"]

    def test_cimzia_one_route_only_is_manual_review(self):
        """The policy has a Part D route and a Part B route and the chart does not say which one the request is.
        Meeting only one of them is therefore manual review, never an automatic pass."""
        for name in ("Remicade 100 MG", "Inflectra 100 MG", "infliximab-dyyb 100 MG", "Simponi Aria 50 MG"):
            with self.subTest(part_b_only=name):
                self.assertEqual(self.decision("cimzia", [name]), "manual review")
        for names in (["Humira 40 MG", "Enbrel 50 MG"], ["Humira 40 MG", "Rinvoq 15 MG"], ["Enbrel 50 MG", "Rinvoq 15 MG"]):
            with self.subTest(part_d_only=names):
                self.assertEqual(self.decision("cimzia", names), "manual review")

    def test_cimzia_both_routes_met_passes(self):
        for part_d in (["Humira 40 MG", "Enbrel 50 MG"], ["Enbrel 50 MG", "Rinvoq 15 MG"]):
            for part_b in ("Remicade 100 MG", "Simponi Aria 50 MG"):
                with self.subTest(part_d=part_d, part_b=part_b):
                    self.assertEqual(self.decision("cimzia", part_d + [part_b]), "pass")

    def test_orencia_single_route_infliximab_or_golimumab_still_passes(self):
        for name in ("Remicade 100 MG", "Inflectra 100 MG", "infliximab-dyyb 100 MG", "Simponi Aria 50 MG"):
            with self.subTest(name=name):
                self.assertEqual(self.decision("orencia", [name]), "pass")

    def test_cimzia_one_part_d_drug_or_nothing_fails(self):
        for names in (["Humira 40 MG"], ["Rinvoq 15 MG"], ["lisinopril 10 MG"], []):
            with self.subTest(names=names):
                self.assertEqual(self.decision("cimzia", names), "fail")

    def test_orencia_record_has_only_the_infliximab_or_golimumab_route(self):
        """Orencia's Humana record as written has no Part D route: two adalimumab-type drugs do NOT pass."""
        self.assertNotEqual(self.decision("orencia", ["Humira 40 MG", "Enbrel 50 MG"]), "pass")
        self.assertNotEqual(self.decision("orencia", ["lisinopril 10 MG"]), "pass")

    def test_simponi_aria_with_a_dmard_passes(self):
        self.assertEqual(self.decision("simponi_aria", ["methotrexate 100 MG"]), "pass")


@unittest.skipUnless(HAVE, "no sorted records in normalized/")
class DecisionAndDates(unittest.TestCase):
    def test_humana_renewal_severity_is_manual_review_not_pass(self):
        for r, rec, ind, cset, phase, path in SETS:
            if r.endswith("__humana__medicare") and r.split("__")[0] in ("cimzia", "orencia", "simponi_aria") and phase == "continuation":
                res = run_full(r, rec, path, build(r, cset), phase)
                with self.subTest(r):
                    self.assertEqual(res["decision"], "manual review")

    def test_missing_evidence_is_a_fail_not_manual_review(self):
        for rid, rec, ind, cset, phase, path in BASELINES[:20]:
            hard = [l for l, anc in leaf_nodes(cset["root"]) if "ANY" not in anc and l["check"] == "prescriber_specialty"]
            if not hard:
                continue
            c = build_without(rid, cset, {hard[0]["key"]})
            c["practitioners"] = {}
            res = run_full(rid, rec, path, c, phase)
            with self.subTest(rid=rid, phase=phase):
                self.assertEqual(res["decision"], "fail")

    def test_initial_is_judged_on_the_request_date(self):
        for rid, rec, ind, cset, phase, path in BASELINES:
            if phase == "initial":
                self.assertEqual(run_full(rid, rec, path, build(rid, cset), phase)["as_of"], R_DATE, rid)

    def test_renewal_is_judged_on_the_last_follow_up_visit(self):
        for rid, rec, ind, cset, phase, path in BASELINES:
            if phase == "continuation" and ind.get("disease") != "ra":
                with self.subTest(rid):
                    self.assertEqual(run_full(rid, rec, path, build(rid, cset), phase)["as_of"], FU_DATE)

    def test_ra_renewal_uses_the_later_of_last_visit_and_last_dose(self):
        for rid, rec, ind, cset, phase, path in BASELINES:
            if phase == "continuation" and ind.get("disease") == "ra":
                c = build(rid, cset)
                c["medications"].append(med(REQUESTED[rid.split("__")[0]], "2020-09-15", "completed", 100, kind="administration"))
                with self.subTest(rid):
                    self.assertEqual(run_full(rid, rec, path, c, phase)["as_of"], "2020-09-15")

    def test_no_follow_up_means_renewal_date_is_the_request_date(self):
        for rid, rec, ind, cset, phase, path in BASELINES:
            if phase == "continuation":
                c = build(rid, cset)
                c["observations"] = [o for o in c["observations"] if o["date"] <= R_DATE]
                c["medications"] = [m for m in c["medications"] if m["kind"] == "request" or m["date"] <= R_DATE]
                with self.subTest(rid):
                    self.assertEqual(run_full(rid, rec, path, c, phase)["as_of"], R_DATE)


class RollUpOrder(unittest.TestCase):
    """How the results of several lines are combined into one."""
    def test_all_requires_everything_worst_first(self):
        r = lambda *x: roll_up("ALL", list(x))
        self.assertEqual(r(MET, MET), MET)
        self.assertEqual(r(MET, UNCLEAR), UNCLEAR)
        self.assertEqual(r(MET, MISSING), MISSING)
        self.assertEqual(r(UNCLEAR, MISSING), MISSING, "missing evidence outranks manual review (it will fail)")
        self.assertEqual(r(UNCLEAR, MISSING, NOT_MET), NOT_MET)
        self.assertEqual(r(MET, NA), MET, "not-applicable lines are ignored")
        self.assertEqual(r(NA, NA), NA)

    def test_any_needs_one_best_first(self):
        r = lambda *x: roll_up("ANY", list(x))
        self.assertEqual(r(NOT_MET, MET), MET)
        self.assertEqual(r(MISSING, UNCLEAR), UNCLEAR, "an option needing review is not hidden by an option with no data")
        self.assertEqual(r(MISSING, NOT_MET), MISSING)
        self.assertEqual(r(NOT_MET, NOT_MET), NOT_MET)
        self.assertEqual(r(NA, MET), MET)


# ====================================================================== 6. payers, vocab, notes
@unittest.skipUnless(HAVE, "no sorted records in normalized/")
class PayersAndVocab(unittest.TestCase):
    def test_payer_names_map_to_the_right_token(self):
        for name, tok in (("UnitedHealthcare", "uhc"), ("United Healthcare Insurance Co", "uhc"), ("Cigna Health", "cigna"),
                          ("Humana Medicare Advantage", "humana"), ("Blue Shield of California", "blue_shield_ca"),
                          ("Medi-Cal", "bsca"), ("Aetna", None), (None, None)):
            self.assertEqual(V.payer_token(name), tok, name)

    def test_medi_cal_wins_over_blue_shield(self):
        self.assertEqual(V.payer_token("Medi-Cal (Blue Shield Promise)"), "bsca")

    def test_every_record_id_has_a_payer_name_that_finds_it(self):
        toks = {k for k in V.v["payers"] if not k.startswith("_")}
        for rid, (_, rec) in RECORDS.items():
            with self.subTest(rid):
                self.assertIn(rid.split("__")[1], toks)

    def test_pick_record_matches_drug_and_payer_and_nothing_else(self):
        recs = {rid: rec for rid, (_, rec) in RECORDS.items()}
        for rid, rec in recs.items():
            self.assertEqual(pick_record(recs, rec["requested_ingredient"], rid.split("__")[1]), rid)
        self.assertIsNone(pick_record(recs, "omalizumab", "bsca"), "no Medi-Cal asthma record exists")
        self.assertIsNone(pick_record(recs, "adalimumab", "uhc"))

    def test_every_note_tag_used_in_the_code_exists(self):
        """N(ctx, 'TAG') silently drops a tag that is not in vocab.json, which would hide a source note."""
        import re
        code = open(os.path.join(ROOT, "matcher", "checks.py"), encoding="utf-8").read()
        tags = set()
        for m in re.finditer(r"N\(ctx,([^)]*)\)", code):
            tags |= set(re.findall(r'"([A-Z0-9_]+)"', m.group(1)))
        tags |= set(re.findall(r'N\(ctx, tag\)', code) and [])
        tags |= {"ICS_POLICY_NUMBER", "ICS_MEDIUM", "ICS_MAX_STRENGTH", "ICS_HIGH"}      # chosen at run time by _ics_threshold
        for t in sorted(tags):
            with self.subTest(tag=t):
                self.assertIn(t, V.v["source_notes"])

    def test_every_drug_in_a_rule_has_names_so_it_can_match(self):
        for l in LEAVES:
            for ing in (l["params"].get("drugs") or []):
                with self.subTest(l["key"], drug=ing):
                    self.assertTrue(V.drugs.get(ing, {}).get("names"), "no name list: can never match a chart")

    def test_every_measure_used_has_a_loinc_code(self):
        for l in LEAVES:
            m = l["params"].get("measure")
            if m and l["params"].get("op") != "bd_reversibility":
                with self.subTest(l["key"], measure=m):
                    self.assertTrue(l["params"].get("loinc") or V.loinc(m))
            for m in l["params"].get("measures") or []:
                if m != "EXACERBATIONS":
                    with self.subTest(l["key"], measure=m):
                        self.assertTrue(V.loinc(m))


# ====================================================================== 7. chart reader on tiny FHIR files
def bundle(*resources):
    return {"resourceType": "Bundle", "entry": [{"resource": r} for r in resources]}


class ChartReader(unittest.TestCase):
    def read(self, *resources, pracs=None):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "chart.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(bundle(*resources), fh)
            return read_chart(p, pracs)

    @staticmethod
    def order(day, code="312615", display="predniSONE 20 MG", **extra):
        r = {"resourceType": "MedicationRequest", "id": "m" + day, "status": "completed", "authoredOn": day + "T08:00:00Z",
             "medicationCodeableConcept": {"coding": [{"system": "rxnorm", "code": code, "display": display}]},
             "requester": {"reference": "Practitioner/dr1"}}
        r.update(extra)
        return r

    def test_patient_and_condition(self):
        c = self.read({"resourceType": "Patient", "id": "p1", "birthDate": "1980-02-03", "gender": "female", "name": [{"given": ["A"], "family": "B"}]},
                      {"resourceType": "Condition", "id": "c1", "code": {"coding": [{"system": "icd10", "code": "J45.50", "display": "x"}]},
                       "onsetDateTime": "2015-01-01T00:00:00Z", "clinicalStatus": {"coding": [{"code": "active"}]}})
        self.assertEqual(c["patient"]["birth_date"], "1980-02-03")
        self.assertEqual(c["conditions"][0]["codes"][0]["code"], "J45.50")
        self.assertEqual(c["conditions"][0]["onset"], "2015-01-01")

    def test_steroid_course_length_from_start_and_end_dates(self):
        c = self.read(self.order("2019-03-01", dispenseRequest={"validityPeriod": {"start": "2019-03-01T08:00:00Z", "end": "2019-03-06T08:00:00Z"}}))
        self.assertEqual(c["medications"][0]["course_days"], 5)

    def test_steroid_course_length_other_ways_and_unknown(self):
        c = self.read(self.order("2019-03-01", dispenseRequest={"expectedSupplyDuration": {"value": 1, "code": "wk"}}))
        self.assertEqual(c["medications"][0]["course_days"], 7)
        c = self.read(self.order("2019-03-01", dosageInstruction=[{"timing": {"repeat": {"boundsDuration": {"value": 3, "code": "d"}}}}]))
        self.assertEqual(c["medications"][0]["course_days"], 3)
        c = self.read(self.order("2019-03-01", dispenseRequest={"validityPeriod": {"start": "2019-03-01T08:00:00Z"}}))
        self.assertIsNone(c["medications"][0]["course_days"], "no end date = length unknown")
        c = self.read(self.order("2019-03-01"))
        self.assertIsNone(c["medications"][0]["course_days"])

    def test_dose_interval_and_requester(self):
        c = self.read(self.order("2019-03-01", code="1", display="omalizumab",
                                 dosageInstruction=[{"doseAndRate": [{"doseQuantity": {"value": 300, "unit": "mg"}}],
                                                     "timing": {"repeat": {"period": 4, "periodUnit": "wk"}}}]))
        m = c["medications"][0]
        self.assertEqual((m["dose_value"], m["dose_unit"], m["period_days"], m["requester"]), (300, "mg", 28, "Practitioner/dr1"))

    def test_clinic_dose_records_are_flagged_and_not_counted_as_orders(self):
        admin = {"resourceType": "MedicationAdministration", "id": "a1", "status": "completed", "effectiveDateTime": "2019-04-01T10:00:00Z",
                 "medicationCodeableConcept": {"coding": [{"code": "9", "display": "certolizumab"}]}, "dosage": {"dose": {"value": 400, "unit": "mg"}}}
        ref_order = self.order("2019-04-01", medicationReference={"reference": "urn:uuid:x"})
        del ref_order["medicationCodeableConcept"]
        c = self.read(admin, ref_order)
        self.assertTrue(all(m["is_dose_record"] for m in c["medications"]))
        self.assertEqual([m["kind"] for m in c["medications"]].count("administration"), 1)

    def test_observation_procedure_encounter_allergy_coverage(self):
        c = self.read(
            {"resourceType": "Observation", "id": "o1", "code": {"coding": [{"code": "20152-5", "display": "FEV1"}]},
             "valueQuantity": {"value": 62, "unit": "%"}, "effectiveDateTime": "2019-05-01T00:00:00Z"},
            {"resourceType": "Observation", "id": "o2", "code": {"coding": [{"code": "x"}]}, "valueString": "no number"},
            {"resourceType": "Procedure", "id": "pr", "code": {"coding": [{"code": "37968009", "display": "Prick test"}]}, "performedDateTime": "2019-02-01T00:00:00Z"},
            {"resourceType": "Encounter", "id": "e1", "class": {"code": "EMER"}, "period": {"start": "2019-01-05T00:00:00Z"}, "type": [{"coding": [{"code": "183478001"}]}]},
            {"resourceType": "AllergyIntolerance", "id": "al", "code": {"coding": [{"display": "methotrexate"}]}, "recordedDate": "2018-01-01"},
            {"resourceType": "ExplanationOfBenefit", "id": "eob", "billablePeriod": {"start": "2019-01-01"},
             "contained": [{"resourceType": "Coverage", "type": {"text": "UnitedHealthcare"}}]})
        self.assertEqual([(o["loinc"], o["value"]) for o in c["observations"]], [("20152-5", 62)], "an observation with no number is skipped")
        self.assertEqual(c["procedures"][0]["snomed"], "37968009")
        self.assertEqual((c["encounters"][0]["class"], c["encounters"][0]["date"]), ("EMER", "2019-01-05"))
        self.assertEqual(c["allergies"][0]["codes"][0]["display"], "methotrexate")
        self.assertEqual(c["coverage"][0]["payer"], "UnitedHealthcare")

    def test_everything_is_sorted_by_date(self):
        c = self.read(self.order("2019-06-01"), self.order("2018-01-01"), self.order("2019-01-01"))
        self.assertEqual([m["date"] for m in c["medications"]], ["2018-01-01", "2019-01-01", "2019-06-01"])

    def test_practitioner_specialty_lookup(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "practitionerInformation1.json"), "w") as fh:
                json.dump(bundle({"resourceType": "PractitionerRole", "practitioner": {"reference": "Practitioner/dr1"},
                                  "specialty": [{"coding": [{"code": "207RR0500X"}]}]},
                                 {"resourceType": "PractitionerRole", "practitioner": {"identifier": {"system": "npi", "value": "123"}},
                                  "specialty": [{"coding": [{"code": "208D00000X"}]}]}), fh)
            p = load_practitioners(d)
        self.assertEqual(p["Practitioner/dr1"], ["207RR0500X"])
        self.assertEqual(p["Practitioner?identifier=npi|123"], ["208D00000X"])

    def test_empty_bundle_does_not_crash(self):
        c = self.read()
        self.assertEqual(c["medications"], [])


# ====================================================================== 6. product forms a record covers
class CoveredProductForms(unittest.TestCase):
    """UHC Xolair covers only the prefilled syringe / autoinjector (Yusra's benefit_routing note). An order for the clinic vial
    must come back as NO RULE RECORD, as the answer key says, not as a pass/fail against a policy that does not apply."""
    RID = "xolair__uhc__commercial"

    @staticmethod
    def order(code, display="omalizumab"):
        return {"rxnorm": code, "display": display, "kind": "request", "date": "2019-03-01", "status": "active"}

    @classmethod
    def records(cls):
        return {rid: rec for rid, (_, rec) in RECORDS.items()}

    @unittest.skipUnless(HAVE, "no sorted records in normalized/")
    def test_prefilled_syringe_codes_use_the_record(self):
        for code in ("2058946", "2058943", "2673760", "2673761", "2673762", "2673763", "2663920", "2663923", "2058950", "2058949", "2663918", "2663917"):
            with self.subTest(code):
                self.assertEqual(pick_record(self.records(), "omalizumab", "uhc", self.order(code), V), self.RID)

    @unittest.skipUnless(HAVE, "no sorted records in normalized/")
    def test_clinic_vial_and_unknown_codes_get_no_record(self):
        for code in ("1657212", "999", None, "2726008", "1186440"):
            with self.subTest(code):
                self.assertIsNone(pick_record(self.records(), "omalizumab", "uhc", self.order(code), V))

    @unittest.skipUnless(HAVE, "no sorted records in normalized/")
    def test_old_three_argument_call_is_unchanged(self):
        self.assertEqual(pick_record(self.records(), "omalizumab", "uhc"), self.RID)

    @unittest.skipUnless(HAVE, "no sorted records in normalized/")
    def test_other_records_never_limited(self):
        recs = self.records()
        for rid in recs:
            if rid != self.RID:
                with self.subTest(rid):
                    self.assertIsNone(not_covered_reason(rid, self.order("1657212"), V))

    def test_the_only_limited_record_is_xolair_uhc(self):
        lims = {k for k in V.v["record_product_limits"] if not k.startswith("_")}
        self.assertEqual(lims, {self.RID})
        self.assertEqual(V.v["record_product_limits"][self.RID]["covered_rxnorm"],
                         ["2058943", "2058946", "2673760", "2673761", "2673762", "2673763", "2663920", "2663923", "2058950", "2058949", "2663918", "2663917"])

    @unittest.skipUnless(HAVE, "no sorted records in normalized/")
    def test_evaluate_file_says_no_rule_record_for_vial_chart(self):
        from matcher.engine import evaluate_file
        def bundle_for(code, display):
            return bundle(
                {"resourceType": "Patient", "id": "p1", "birthDate": "1980-01-01", "gender": "female"},
                {"resourceType": "Condition", "id": "c1", "code": {"coding": [{"system": "icd10", "code": "J45.50", "display": "asthma"}]},
                 "onsetDateTime": "2015-01-01T00:00:00Z", "clinicalStatus": {"coding": [{"code": "active"}]}},
                ChartReader.order("2019-03-01", code=code, display=display, status="active"),
                {"resourceType": "ExplanationOfBenefit", "id": "eob", "billablePeriod": {"start": "2019-01-01"},
                 "contained": [{"resourceType": "Coverage", "type": {"text": "UnitedHealthcare"}}]})
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            json.dump(bundle_for("1657212", "omalizumab 150 MG Injection [Xolair]"), open(p, "w"))
            res, err = evaluate_file(p, NORM, V)
            self.assertIsNone(res)
            self.assertTrue(err.startswith("NO RULE RECORD"), err)
            self.assertIn("1657212", err)
            json.dump(bundle_for("2058946", "Xolair 150 MG in 1 ML Prefilled Syringe"), open(p, "w"))
            res, err = evaluate_file(p, NORM, V)
            self.assertIsNone(err)
            self.assertEqual(res["record_id"], self.RID)


if __name__ == "__main__":
    unittest.main(verbosity=2)