"""Evaluate one patient chart against one sorted rule record (SDS 4.3). No AI, same input -> same output."""
import glob
import hashlib
import json
import os
import uuid
from collections import Counter
from datetime import datetime, timezone

from .checks import CHECKS, MET, NOT_MET, MISSING, UNCLEAR, NA, R

MATCHER_VERSION = "0.1.0"


# ------------------------------------------------------------------ roll-up (SDS 4.3, exactly)
def roll_up(kind, results):
    live = [r for r in results if r != NA]
    if not live:
        return NA
    # ALL: Not Met > Missing > Unclear > Met (as in SDS 4.3).
    # ANY: Met > Unclear > Missing. Changed from Met > Missing > Unclear so that an option that needs manual review is
    # not hidden by a sibling option the chart simply has no data for. To go back to the SDS order, swap the last two.
    order = (NOT_MET, MISSING, UNCLEAR) if kind in ("ALL", "AND") else (MET, UNCLEAR, MISSING)
    for r in order:
        if r in live:
            return r
    return MET if kind in ("ALL", "AND") else NOT_MET


def eval_node(node, chart, ctx, attested=False):
    if node["node_type"] == "criterion":
        if (node.get("applies_when") or {}).get("never"):
            res = R(NA, "APPLIES_WHEN_FALSE", "not a requirement (waiver or note)")
        elif (node.get("params") or {}).get("wording_flags"):
            # the sorter found a word in the policy sentence that no field represents (sort_criteria.py, "wording_flags"):
            # an automatic Met / Not Met would ignore that word, so this goes to a person
            res = R(UNCLEAR, "INSUFFICIENT_DETAIL", "; ".join(node["params"]["wording_flags"]))
        else:
            try:
                res = CHECKS[node["check"]](node.get("params") or {}, chart, dict(ctx, leaf_text=node.get("text") or ""))
            except Exception as e:  # a bad record line must never crash an evaluation
                res = R(UNCLEAR, "INSUFFICIENT_DETAIL", f"could not evaluate: {type(e).__name__}: {e}")
        if attested and res["reason_code"] == "ATTESTATION_REQUIRED":
            res = dict(res, result=MET)
        return {"node_type": "criterion", "key": node["key"], "criterion_id": node["criterion_id"],
                "text": node["text"], "check": node["check"], **res}
    kids = [eval_node(c, chart, ctx, attested) for c in node["children"]]
    if ROUTE_GROUP_MARKER in (node.get("label") or "").lower():
        kids = _route_group(kids)
    return {"node_type": "group", "operator": node["operator"], "label": node.get("label"),
            "result": roll_up(node["operator"], [k["result"] for k in kids]), "children": kids}


# Humana's RA policy has one requirement per request type: Part D (two preferred drugs) or Part B (infliximab / Simponi Aria).
# The policy does not say how to tell which one applies, and a chart does not carry it. So we do not guess:
# both routes met = Met (it holds either way); neither met = not met; exactly one met = manual review.
ROUTE_GROUP_MARKER = "by request type"
ROUTE_REASON = ("this route is met, but the policy has a separate route for the other request type (Part D or Part B) that is not met, "
                "and the chart does not say which type this request is: manual review")


def _demote_met(n):
    """Turn every Met line under n into Unclear (keeping its evidence), and roll the groups back up."""
    if n["node_type"] == "criterion":
        if n["result"] == MET:
            return dict(n, result=UNCLEAR, reason_code="INSUFFICIENT_DETAIL", reason_text=ROUTE_REASON)
        return n
    kids = [_demote_met(c) for c in n["children"]]
    return dict(n, children=kids, result=roll_up(n["operator"], [k["result"] for k in kids]))


def _route_group(kids):
    live = [k for k in kids if k["result"] != NA]
    if any(k["result"] == MET for k in live) and not all(k["result"] == MET for k in live):
        return [_demote_met(k) if k["result"] == MET else k for k in kids]
    return kids


def collect_notes(tree):
    """Source notes of every checked criterion, once each, for the 'Notes' section at the end of the output."""
    seen, out = set(), []
    for l in leaves(tree):
        for note in l.get("notes") or []:
            if note not in seen:
                seen.add(note)
                out.append({"criterion": l["text"][:100], "note": note})
    return out


def open_items(n):
    """Criteria still blocking: Not Met / Missing / Unclear, skipping 'any one of' groups that are already Met."""
    if n["node_type"] == "criterion":
        return [n] if n["result"] in (MISSING, UNCLEAR, NOT_MET) else []
    if n["result"] in (MET, NA):
        return []
    return [x for c in n["children"] for x in open_items(c)]


def leaves(n):
    return [n] if n["node_type"] == "criterion" else [x for c in n["children"] for x in leaves(c)]


# ------------------------------------------------------------------ picking request, record, criteria set
def load_sorted_records(folder):
    out = {}
    for f in glob.glob(os.path.join(folder, "*__*.json")):
        out[os.path.basename(f)[:-5]] = f
    return out


def find_request(chart, vocab, ingredients):
    """The drug request to evaluate: earliest ACTIVE order for a drug that has a rule record (else earliest order)."""
    cands = [m for m in chart["medications"] if m["kind"] == "request" and not m.get("is_dose_record")
             and vocab.ingredient_of(m, ingredients)]
    if not cands:
        return None, None
    active = [m for m in cands if m["status"] == "active"]
    req = sorted(active or cands, key=lambda m: m["date"])[0]
    return req, vocab.ingredient_of(req, ingredients)


def payer_on(chart, day):
    best = [c for c in chart["coverage"] if c["date"] and c["date"] <= day]
    return best[-1]["payer"] if best else None


def not_covered_reason(record_id, request, vocab):
    """Some records cover only certain product forms (vocab.json: record_product_limits). Returns a sentence saying why this
    order is outside the record, or None if the record applies. A record with no entry there applies to every order of the drug.
    An order whose RxNorm code is missing or not on the covered list is outside the record: that sends it to a person instead of
    giving an automatic answer from a policy that may not apply."""
    lim = (vocab.v.get("record_product_limits") or {}).get(record_id)
    if not lim or request is None:
        return None
    code = request.get("rxnorm")
    if code in lim["covered_rxnorm"]:
        return None
    named = (lim.get("not_covered_names") or {}).get(code)
    return (f"order code {code or 'not given'}" + (f" ({named})" if named else "")
            + " is not a product form this record covers (covered codes: " + ", ".join(lim["covered_rxnorm"]) + ")")


def pick_record(records, ingredient, payer_token, request=None, vocab=None):
    """records: {record_id: sorted_record dict}. Match drug ingredient + payer part of the record id.
    If request AND vocab are given, a record that does not cover the ordered product form is skipped (returns None)."""
    for rid, rec in records.items():
        parts = rid.split("__")
        if rec.get("requested_ingredient") == ingredient and len(parts) >= 2 and parts[1] == payer_token:
            if request is not None and vocab is not None and not_covered_reason(rid, request, vocab):
                return None
            return rid
    return None


def pick_set(record, chart, phase):
    """Indication by the patient's diagnosis codes; tier medically_necessary if the indication has one (plan decision 6)."""
    codes = {x["code"] for c in chart["conditions"] for x in c["codes"] if x.get("code")}
    for ind in record["indications"]:
        if not ind.get("disease"):
            continue
        sets = ind["criteria_sets"]
        if not any(s["in_scope"] for s in sets):
            continue
        dz_pref = tuple({c[:3] for c in ind.get("icd10_codes") or [] if c} or [])
        # fall back to the disease's own codes when the record lists none
        from_leaf = [l for s in sets for l in leaves(s["root"]) if l["check"] == "diagnosis"]
        if from_leaf:
            dz_pref = tuple(from_leaf[0]["params"].get("icd10_prefixes") or []) or dz_pref
        if dz_pref and not any(c.startswith(dz_pref) for c in codes):
            continue
        tiers = [s for s in sets if s["therapy_phase"] == phase] or [s for s in sets if s["therapy_phase"] is None]   # no phase = applies to both
        mn = [s for s in tiers if s["tier"] == "medically_necessary"]
        if mn or tiers:
            return ind, (mn or tiers)[0]
    return None, None


# ------------------------------------------------------------------ main entry
def evaluate(record, chart, vocab, phase="initial", request=None, record_path=None, disease_hint=None):
    """Returns one evaluation dict in the format of contracts/evaluation_format.md."""
    ingredients = [record["requested_ingredient"]]
    if request is None:
        request, _ = find_request(chart, vocab, ingredients)
    if request is None:
        raise ValueError("no order for this record's drug in the chart")
    start = request["date"]
    ind, cset = pick_set(record, chart, phase)
    if cset is None:
        raise ValueError(f"no {phase} criteria set in {record['record_id']} matches the patient's diagnosis")
    if phase == "initial":
        as_of, as_of_src = start, "date of the drug request (MedicationRequest.authoredOn)"
    else:
        later = [o["date"] for o in chart["observations"] if o["date"] and o["date"] > start]
        as_of_src = "last follow-up visit with results after the start (as in the answer keys)"
        if ind.get("disease") == "ra":
            # RA charts keep recording clinic doses of the requested drug after the last lab visit; the RA answer key
            # counts time on the drug up to the last dose, so the renewal date is the later of the two. RA only: asthma is unchanged.
            later += [m["date"] for m in chart["medications"] if m.get("kind") == "administration" and m["date"]
                      and m["date"] > start and vocab.med_matches(m, record["requested_ingredient"])]
            as_of_src = "last follow-up visit with results or last clinic dose of the requested drug after the start (RA)"
        as_of = max(later) if later else start
    ctx = {"vocab": vocab, "as_of": as_of, "start": start, "request": request, "phase": phase}
    tree = eval_node(cset["root"], chart, ctx)
    tree_att = eval_node(cset["root"], chart, ctx, attested=True)
    lv = leaves(tree)
    sha = hashlib.sha256(open(record_path, "rb").read()).hexdigest() if record_path else None
    return {
        "format": "evaluation/v1", "evaluation_id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "matcher_version": MATCHER_VERSION,
        "patient_id": chart["patient"].get("id"), "patient_file": chart.get("source_file"),
        "record_id": record["record_id"], "record_status": record.get("status"), "sorted_record_sha256": sha,
        "indication_id": ind["indication_id"], "tier": cset["tier"], "therapy_phase": phase,
        "as_of": as_of, "as_of_source": as_of_src,
        "root_result": tree["result"], "root_result_if_attested": tree_att["result"],
        # pass = every criterion Met. manual review = nothing Not Met/Missing, but at least one criterion the policy leaves
        # undefined or the chart cannot show (Unclear). fail = something is Not Met or Missing.
        "decision": "pass" if tree_att["result"] == MET else "manual review" if tree_att["result"] == UNCLEAR else "fail",
        "manual_review_reasons": [{"criterion": l["text"][:100], "why": l["reason_text"]} for l in lv if l["result"] == UNCLEAR],
        "notes": collect_notes(tree),
        "counts": dict(Counter(l["result"] for l in lv)),
        "tree": tree,
        "outstanding": [{"key": l["key"], "text": l["text"], "result": l["result"], "reason_code": l["reason_code"],
                         "what_is_needed": l["reason_text"]} for l in open_items(tree)],
    }


def evaluate_file(patient_path, sorted_folder, vocab, practitioners=None, phase="initial", reader=None):
    """Convenience: read a chart, find its request and payer, pick the matching record, evaluate."""
    from .chart_reader_synthea import read_chart
    chart = (reader or read_chart)(patient_path, practitioners)
    paths = load_sorted_records(sorted_folder)
    records = {rid: json.load(open(p, encoding="utf-8")) for rid, p in paths.items()}
    ingredients = sorted({r["requested_ingredient"] for r in records.values() if r.get("requested_ingredient")})
    req, ing = find_request(chart, vocab, ingredients)
    if not req:
        return None, "no drug with a rule record ordered in this chart"
    payer = payer_on(chart, req["date"])
    tok = vocab.payer_token(payer)
    rid = pick_record(records, ing, tok, req, vocab)
    if not rid:
        why = ""
        plain = pick_record(records, ing, tok)
        if plain:
            why = ": " + not_covered_reason(plain, req, vocab)
        return None, f"NO RULE RECORD for {ing} + {payer}{why}"
    return evaluate(records[rid], chart, vocab, phase, req, paths[rid]), None