"""Rule records: load them from the two repos into the database, and turn them into the shapes the UI expects.

Sources (nothing is copied; files are read where they are):
  sorted record   MATCHER_DIR/normalized/<record_id>.json          (Sakina; what the matcher reads)
  original record PHASE1_DIR/claude-generated/**/<record_id>.json  (Yusra; policy number, section and page of each criterion)
                  or PHASE1_DIR/samples_rr/<record_id>.json
                  or MATCHER_DIR/record_fixes/<record_id>.json      (Sakina's corrected copy wins, if that folder exists)
  policy PDF      PHASE1_DIR/drug-payer_policies/<payer folder>/...

The shapes (RuleRecordSummary, RuleRecordDetail, ReviewItem) follow contracts/api.md. The logic is a port of
Maria's scripts/make_review_data.py, so the screens get exactly what they were built against.
"""
import copy
import difflib
import glob
import hashlib
import json
import logging
import os
import re
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config
from ..models import Patient, ReviewItem, RuleRecord
from . import plain_item
from ..timeutil import iso

log = logging.getLogger("pa.records")
PAYER_FOLDER = {"uhc": "UHC", "cigna": "Cigna", "humana": "Humana", "blue_shield_ca": "Blue-Shield",
                "blue_shield": "Blue-Shield", "bsca": "Blue-Shield"}


# ------------------------------------------------------------------ small helpers
def leaves(node):
    if node.get("node_type") == "criterion":
        yield node
    else:
        for c in node.get("children") or []:
            yield from leaves(c)


def sha256_bytes(obj) -> str:
    """Fingerprint of a record held in memory (an uploaded one has no file)."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def base_of(record_id: str) -> str:
    """orencia__uhc__commercial__v2 -> orencia__uhc__commercial (the drug__payer__plan part)."""
    return re.sub(r"__v\d+$", "", record_id)


def plan_type_of(record_id: str) -> str:
    return base_of(record_id).split("__")[-1].replace("_", " ").title()


def item_id_for(record_id: str, key: str) -> str:
    """Stable id: the same criterion keeps the same review item id when the records are reloaded."""
    return "rv-" + hashlib.sha1(f"{record_id}|{key}".encode()).hexdigest()[:12]


def pdf_url_for(record: RuleRecord) -> str | None:
    return f"/rule-records/{record.record_id}/pdf" if record.pdf_path else None


# ------------------------------------------------------------------ finding files
def original_index() -> dict[str, Path]:
    """record_id -> original rule record file. Later entries win."""
    idx: dict[str, Path] = {}
    for pattern in (config.PHASE1_DIR / "samples_rr" / "*.json",
                    config.PHASE1_DIR / "claude-generated" / "**" / "*.json",
                    config.MATCHER_DIR / "record_fixes" / "*.json"):
        for f in sorted(glob.glob(str(pattern), recursive=True)):
            idx[Path(f).stem] = Path(f)
    return idx


def find_pdf(record_id: str, original: dict) -> Path | None:
    payer = record_id.split("__")[1] if "__" in record_id else ""
    folder = config.PHASE1_DIR / "drug-payer_policies" / PAYER_FOLDER.get(payer, "")
    if not folder.is_dir():
        return None
    files = sorted(p.name for p in folder.glob("*.pdf"))
    base = os.path.basename(str((original.get("policy_source") or {}).get("pdf_path") or "").replace("\\", "/"))
    if base in files:
        return folder / base
    # the file names in the repo are sometimes spelled differently (cimizia, simponia): take the closest one
    want = base or record_id.split("__")[0]
    close = difflib.get_close_matches(want.lower(), [f.lower() for f in files], n=1, cutoff=0.8)
    if close:
        return folder / files[[f.lower() for f in files].index(close[0])]
    return None


# ------------------------------------------------------------------ building the UI shapes
def _source_lookup(original: dict) -> dict:
    """(indication_id, tier, phase, criterion_id) -> [(description, source, criticality)]"""
    out: dict = {}
    for ind in original.get("indications", []):
        for cs in ind.get("criteria_sets", []):
            k = (ind.get("indication_id"), cs.get("tier"), cs.get("therapy_phase"))
            for lf in leaves(cs.get("root") or {}):
                out.setdefault(k + (lf.get("criterion_id"),), []).append(
                    (lf.get("description") or "", lf.get("source") or {}, lf.get("criticality")))
    return out


def build(record_id: str, sorted_rec: dict, original: dict, pdf_path: Path | None):
    """Returns (detail_without_status, review_items). review_items: list of (key, item_json)."""
    srcs = _source_lookup(original)
    pdf_url = f"/rule-records/{record_id}/pdf" if pdf_path else None
    items = []
    indications = []
    for ind in sorted_rec["indications"]:
        sets = []
        for cs in ind["criteria_sets"]:
            def slim(n, ind=ind, cs=cs):
                if n["node_type"] != "criterion":
                    return {"node_type": "group", "operator": n.get("operator", "ALL"), "label": n.get("label"),
                            "children": [slim(c) for c in n.get("children") or []]}
                cands = srcs.get((ind["indication_id"], cs["tier"], cs["therapy_phase"], n["criterion_id"]), [])
                match = next((c for c in cands if c[0] == n["text"]), cands[0] if cands else ("", {}, None))
                src = match[1]
                leaf = {"node_type": "criterion", "key": n["key"], "criterion_id": n["criterion_id"], "text": n["text"],
                        "check": n["check"], "params": n.get("params"), "notes": n.get("notes", []),
                        "needs_review": bool(n.get("needs_review")), "review_reasons": n.get("review_reasons", []),
                        "criticality": match[2], "corrected": n.get("corrected"),
                        "source": {"section": src.get("section"), "page": src.get("page"), "policy": src.get("policy")}}
                if leaf["needs_review"]:
                    items.append((n["key"], {
                        "item_id": item_id_for(record_id, n["key"]),
                        "record_id": record_id, "drug": sorted_rec.get("drug"), "payer": sorted_rec.get("payer"),
                        "key": n["key"], "criterion_id": n["criterion_id"], "text": n["text"],
                        "check": n["check"], "params": n.get("params"), "notes": n.get("notes", []),
                        "reasons": n.get("review_reasons", []), "in_scope": bool(n.get("in_scope")),
                        "indication_name": ind["indication_name"], "tier": cs["tier"], "phase": cs["therapy_phase"],
                        "source": leaf["source"], "pdf_url": pdf_url,
                    }))
                return leaf
            sets.append({"tier": cs["tier"], "therapy_phase": cs["therapy_phase"], "in_scope": bool(cs.get("in_scope")),
                         "root": slim(cs["root"])})
        indications.append({"indication_id": ind["indication_id"], "indication_name": ind["indication_name"],
                            "disease": ind.get("disease"), "icd10_codes": ind.get("icd10_codes") or [], "criteria_sets": sets})
    ps = original.get("policy_source") or {}
    notes = (original.get("review") or {}).get("notes")
    detail = {
        "record_id": record_id, "drug": sorted_rec.get("drug"), "requested_ingredient": sorted_rec.get("requested_ingredient"),
        "payer": sorted_rec.get("payer"), "plan_type": plan_type_of(record_id),
        "policy": {"policy_number": ps.get("policy_number"), "effective_date": ps.get("effective_date"),
                   "retrieved_date": ps.get("retrieved_date"), "document_sha256": ps.get("document_sha256")},
        "pdf_url": pdf_url,
        "review_note": " ".join(notes) if isinstance(notes, list) else notes,
        "indications": indications,
    }
    return detail, items


# ------------------------------------------------------------------ loading into the database
def upsert(db: Session, record_id: str, sorted_rec: dict, sorted_sha: str, original: dict, pdf_path: Path | None) -> str:
    """Add a record, or refresh it if its sorted file changed. Keeps status, approvals and review decisions."""
    rec = db.get(RuleRecord, record_id)
    if rec and rec.source == "upload":
        log.warning("rule record %s: also uploaded through the app; the uploaded version is kept, the repo file ignored", record_id)
        return "skipped"
    if rec and rec.sorted_sha256 == sorted_sha:
        return "unchanged"
    detail, items = build(record_id, sorted_rec, original, pdf_path)
    fields = dict(drug=sorted_rec.get("drug") or "", requested_ingredient=sorted_rec.get("requested_ingredient"),
                  payer=sorted_rec.get("payer") or "", plan_type=plan_type_of(record_id), original_json=original,
                  sorted_json=sorted_rec, sorted_sha256=sorted_sha, detail_json=detail,
                  pdf_path=str(pdf_path) if pdf_path else None)
    what = "updated" if rec else "added"
    if rec:
        for k, v in fields.items():
            setattr(rec, k, v)
    else:
        in_use_other = db.scalar(select(RuleRecord.record_id).where(RuleRecord.base_id == record_id, RuleRecord.in_use))
        db.add(RuleRecord(record_id=record_id, status=sorted_rec.get("status") or "draft", base_id=record_id, version=1,
                          in_use=in_use_other is None, source="repo", **fields))
        db.flush()
    existing = {it.criterion_key: it for it in db.scalars(select(ReviewItem).where(ReviewItem.record_id == record_id))}
    for key, item_json in items:
        if key in existing:
            existing.pop(key).item_json = item_json        # text or check may have changed; the decision stays
        else:
            db.add(ReviewItem(item_id=item_json["item_id"], record_id=record_id, criterion_key=key, item_json=item_json))
    for gone in existing.values():                         # no longer flagged after Sakina's fixes
        if gone.status == "open":
            db.delete(gone)
    return what


def load_from_repos(db: Session) -> dict:
    """Read every sorted record and load or refresh it. Runs on every start; quick when nothing changed."""
    originals = original_index()
    counts = {"added": 0, "updated": 0, "unchanged": 0, "skipped": 0}
    for f in sorted(glob.glob(str(config.MATCHER_DIR / "normalized" / "*__*.json"))):
        path = Path(f)
        record_id = path.stem
        try:
            sorted_rec = json.loads(path.read_text(encoding="utf-8"))
            orig_path = originals.get(record_id)
            if not orig_path:
                log.warning("rule record %s: no original record found in the Phase 1 repo; skipped", record_id)
                counts["skipped"] += 1
                continue
            original = json.loads(orig_path.read_text(encoding="utf-8"))
            pdf = find_pdf(record_id, original)
            if not pdf:
                log.warning("rule record %s: policy PDF not found; 'Open PDF' will be unavailable", record_id)
            counts[upsert(db, record_id, sorted_rec, sha256_of(path), original, pdf)] += 1
        except Exception:
            log.exception("rule record %s could not be loaded; skipped", record_id)
            db.rollback()
            counts["skipped"] += 1
    db.commit()
    log.info("rule records: %s", counts)
    return counts


# ------------------------------------------------------------------ review groups (decided with Hamayel, Dec 2026)
# Every review item goes in one of three groups, worked out from its stored reasons (nothing new is stored):
#   check_pdf       Yusra's Phase 1 checks raised an ERROR: the record may not match the PDF.        blocks approval
#   needs_decision  Sakina's sorter could not turn it into an automatic check (vague wording, no code,
#                   no drug recognised...), or a select_by fork the sorter cannot read yet.             blocks approval
#   note            only Yusra's WARNINGS (e.g. worded slightly differently from the PDF).             does not block
# If an item has reasons from more than one group, the most serious group wins (check_pdf > needs_decision > note).
# Rule: a record cannot be approved while a blocking item is open, or while ANY item was rejected
# (a rejected item means the record is wrong; the policy has to be uploaded again).
GROUPS = {
    "check_pdf": {"label": "Check against the PDF", "rank": 0, "blocking": True},
    "needs_decision": {"label": "Needs a decision", "rank": 1, "blocking": True},
    "note": {"label": "Note", "rank": 2, "blocking": False},
}
PHASE1 = re.compile(r"^Phase 1 check \((error|warning), ([^)]+)\): (.*)$", re.S)

# Yusra's check names -> short plain sentences. The AI reviewer's own sentence (llm_*) is used as it is: it names the problem.
PHASE1_PLAIN = {
    "no_source_match": "Can't find this requirement's wording in the PDF.",
    "paraphrased": "Worded differently from the PDF.",
    "page_missing": "No PDF page is recorded for this requirement.",
    "possibly_missing": "The PDF may have a requirement that is not in the record.",
    "inconsistent_parameters": "The numbers in this requirement contradict each other.",
    "wording_changed": "Worded slightly differently from the PDF.",
    "condition_skipped": "A condition the policy lists is missing from this record: its heading was not found in the PDF text.",
}
# the verifier's internal word codes -> what the person reads
MEANING_PLAIN = {"GE": "'at least'", "LE": "'at most'", "NEG": "'not' / 'no'", "ANDOR": "'and/or'", "CONTRA": "'contraindicated'",
                 "EXCEPT": "'unless / except'", "ONLY": "'only'", "ANY": "'any'", "EVERY": "'each / every'",
                 "CONCOMITANT": "'together with'", "PREFERRED": "'preferred'", "PRESCRIBER": "'according to the prescriber'",
                 "TIME": "a time limit", "IE": "'i.e.' (closed list)", "EG": "'e.g.' (examples)"}
# Sakina's sorter reasons (matched by how they start) -> short plain sentences.
SORTER_PLAIN = [
    ("no response measure", "Doesn't say how a good response is measured."),
    ("no ICD-10 codes", "No diagnosis codes, so it can't be matched automatically."),
    ("no automatic check", "Too vague to check automatically."),
    ("no drug or drug class recognised", "Drug names not recognised."),
    ("no drug recognised", "Drug names not recognised."),
    ("procedure has no code", "No procedure code known."),
    ("age number not found", "No age number found."),
    ("lab threshold not found", "No lab cut-off found."),
    ("select_by is not supported", "A 'depends on the plan' group the sorter can't read yet: its requirements would NOT be checked."),
    ("copied from the record's exclusions", "Added automatically: the policy-wide 'no combination with another biologic' rule."),
    ("the policy words a dose level", "The policy says 'high-dose' or 'maximum', but the dose can't be checked for these drugs: needs manual review."),
    ("the policy words something no number can check", "Wording only a person can judge: needs manual review."),
    ("the record's fields do not follow the typed contract", "This requirement's fields are not in the agreed format: re-extract it or fix it by hand."),
]


def _phase1_text(kind: str, message: str) -> str:
    """One short sentence for a Phase 1 finding."""
    if kind.startswith("llm_"):         # the AI reviewer wrote a specific sentence: keep it, drop the quote and the advice
        return re.split(r"\s*(?:PDF says:|Suggestion:)", message)[0].strip()
    text = PHASE1_PLAIN.get(kind) or re.split(r"\s*Suggestion:", message)[0].strip()
    if kind == "paraphrased":
        m = re.search(r"it drops: ([A-Z, ]+?)(?:\s+Suggestion:|\s*$)", message)
        if m:
            words = [MEANING_PLAIN.get(w.strip(), w.strip()) for w in m.group(1).split(",") if w.strip()]
            text += " May have lost: " + ", ".join(words) + "."
    return text


PROCESS_NOTES = ("copied from the record's exclusions",)   # steps the backend did by rule: shown as a note, they never block


def _reason_group(reason: str) -> str:
    m = PHASE1.match(reason)
    if m:
        return "check_pdf" if m.group(1) == "error" else "note"
    if reason.startswith(PROCESS_NOTES):
        return "note"
    return "needs_decision"


def is_deferred(item_json: dict | None) -> bool:
    """A flag about a condition the matcher does not score (in_scope is explicitly False). It is kept, but it is not
    shown in the queue and it never blocks approval: nobody can be matched against that condition anyway."""
    return (item_json or {}).get("in_scope") is False


def is_hidden(item_json: dict | None) -> bool:
    """Not shown in the review queue by default: notes and deferred items. Both stay stored and can be asked for."""
    return is_deferred(item_json) or group_of(((item_json or {}).get("reasons")) or []) == "note"


def group_of(reasons: list[str]) -> str:
    groups = [_reason_group(r) for r in reasons] or ["needs_decision"]
    return min(groups, key=lambda g: GROUPS[g]["rank"])


def plain_reason(reason: str) -> dict:
    """One stored reason -> {group, who, text (plain words), detail (the original message)}."""
    m = PHASE1.match(reason)
    if m:
        severity, kind, message = m.groups()
        who = "AI reviewer (Phase 1)" if kind.startswith("llm_") else "Text check (Phase 1)"
        return {"group": "check_pdf" if severity == "error" else "note", "who": who, "kind": kind,
                "text": _phase1_text(kind, message), "detail": message}
    for start, text in SORTER_PLAIN:
        if reason.lower().startswith(start.lower()):
            return {"group": "needs_decision", "who": "Sorter (Phase 2)", "kind": start, "text": text, "detail": reason}
    return {"group": "needs_decision", "who": "Sorter (Phase 2)", "kind": "other", "text": reason, "detail": reason}


def _blank_state() -> dict:
    return {"check_pdf": 0, "needs_decision": 0, "note": 0, "deferred": 0, "rejected": 0, "decided": 0, "total": 0}


def _finish_state(st: dict) -> dict:
    blocking = st["check_pdf"] + st["needs_decision"]
    parts = []
    if st["check_pdf"]:
        parts.append(f"{st['check_pdf']} to check against the PDF")
    if st["needs_decision"]:
        parts.append(f"{st['needs_decision']} need{'s' if st['needs_decision'] == 1 else ''} a decision")
    if st["rejected"]:
        blocked = f"{st['rejected']} item(s) were rejected, so this version can't be approved. Upload the policy again."
    elif blocking:
        blocked = f"{blocking} flagged item(s) still need a decision."
    else:
        blocked = None
    if st["rejected"]:
        parts.insert(0, f"{st['rejected']} rejected")
    text = " · ".join(parts) if parts else ("Ready to approve" if st["total"] else "Nothing flagged")
    if not blocked and parts:
        text += " · ready to approve"
    return {**st, "blocking_open": blocking, "can_approve": blocked is None, "blocked_because": blocked, "summary_text": text}


def review_states(db: Session, record_id: str | None = None) -> dict[str, dict]:
    """record_id -> counts of OPEN items per group, rejected count, whether it can be approved, and a summary line."""
    q = select(ReviewItem.record_id, ReviewItem.status, ReviewItem.decision, ReviewItem.item_json)
    if record_id:
        q = q.where(ReviewItem.record_id == record_id)
    states: dict[str, dict] = {}
    for rid, status, decision, item_json in db.execute(q):
        st = states.setdefault(rid, _blank_state())
        st["total"] += 1
        if status == "open":
            if is_deferred(item_json):
                st["deferred"] += 1       # out-of-scope condition: kept, but not counted as work for the reviewer
            else:
                st[group_of((item_json or {}).get("reasons") or [])] += 1
        else:
            st["decided"] += 1
            if decision == "reject":
                st["rejected"] += 1
    return {rid: _finish_state(st) for rid, st in states.items()}


def review_state(db: Session, record_id: str) -> dict:
    return review_states(db, record_id).get(record_id) or _finish_state(_blank_state())


# ------------------------------------------------------------------ shapes for the routes
def open_counts(db: Session) -> dict[str, int]:
    """Open BLOCKING items per record (notes are not counted)."""
    return {rid: st["blocking_open"] for rid, st in review_states(db).items()}


def summary_out(r: RuleRecord, state: dict, has_patients: bool) -> dict:
    all_leaves = [l for ind in r.sorted_json["indications"] for cs in ind["criteria_sets"] for l in leaves(cs["root"])]
    return {"record_id": r.record_id, "drug": r.drug, "payer": r.payer, "plan_type": r.plan_type, "status": r.status,
            "diseases": sorted({i["disease"] for i in r.sorted_json["indications"] if i.get("disease")}),
            "indication_count": len(r.sorted_json["indications"]), "criteria_count": len(all_leaves),
            # needs_review_count = open items that block approval (notes left out), so the tile matches the button
            "needs_review_count": state["blocking_open"], "has_patients": has_patients,
            "review_summary": with_record(state, r), **version_out(r)}


def version_out(r: RuleRecord) -> dict:
    """Extra fields (not in api.md): which version this is and whether patient checks use it."""
    return {"base_id": r.base_id or r.record_id, "version": r.version or 1, "in_use": bool(r.in_use),
            "source": r.source or "repo", "run_id": r.run_id, "approved_into": r.approved_into}


def with_record(state: dict, r: RuleRecord) -> dict:
    """A version that was approved WITH corrections is done: the corrected copy is the one that counts."""
    if not r.approved_into:
        return state
    return {**state, "can_approve": False, "blocked_because": f"Already approved with corrections as {r.approved_into}.",
            "summary_text": f"Approved with corrections as {r.approved_into}"}


def records_with_patients(db: Session) -> set[str]:
    return set(db.scalars(select(Patient.record_id).where(Patient.record_id.is_not(None)).distinct()))


def _walk_leaves(node):
    if node.get("node_type") == "criterion":
        yield node
    for c in node.get("children") or []:
        yield from _walk_leaves(c)


def detail_out(r: RuleRecord, items: list[ReviewItem] | None = None, state: dict | None = None) -> dict:
    """The record page. Tags on each requirement come from the SAME review items as the queue, so both agree:
    a requirement with any review item (Yusra's check, the sorter, or both) gets needs_review=true and its group."""
    detail = copy.deepcopy(r.detail_json)
    items = [it for it in items or [] if not is_hidden(it.item_json)]      # notes and out-of-scope flags stay out of the page
    by_key = {it.criterion_key: it for it in items}
    used = set()
    for ind in detail.get("indications", []):
        for cs in ind.get("criteria_sets", []):
            for lf in _walk_leaves(cs.get("root") or {}):
                it = by_key.get(lf.get("key"))
                if it is None:
                    lf.update(needs_review=False, review_reasons=[], review_group=None, review_item_id=None,
                              review_status=None)
                    continue
                used.add(it.criterion_key)
                reasons = (it.item_json or {}).get("reasons") or []
                lf.update(needs_review=True, review_reasons=[plain_reason(x)["text"] for x in reasons],
                          review_group=group_of(reasons), review_item_id=it.item_id, review_status=it.status)
    # flags that are not about one requirement (e.g. "the renewal set is missing", a select_by fork)
    other = []
    for it in items:
        if it.criterion_key in used:
            continue
        j = it.item_json or {}
        reasons = j.get("reasons") or []
        other.append({"item_id": it.item_id, "indication_name": j.get("indication_name"), "text": j.get("text"),
                      "group": group_of(reasons), "reasons": [plain_reason(x)["text"] for x in reasons],
                      "status": it.status, "decision": it.decision})
    other.sort(key=lambda o: GROUPS[o["group"]]["rank"])
    return {**detail, "status": r.status, "approved_by": r.approved_by, "approved_at": iso(r.approved_at),
            "pdf_url": pdf_url_for(r), "review_summary": with_record(state or _finish_state(_blank_state()), r),
            "review": (r.sorted_json or {}).get("review"),
            "record_flags": other, **version_out(r)}


def item_out(it: ReviewItem) -> dict:
    decision = None
    if it.status == "decided":
        decision = {"decision": it.decision, "corrected_check": it.corrected_check,
                    "corrected_params": it.corrected_params, "note": it.note or "",
                    "reviewer": it.reviewer, "decided_at": iso(it.decided_at)}
    reasons = (it.item_json or {}).get("reasons") or []
    g = group_of(reasons)
    shown = dict(it.item_json or {})
    if str(shown.get("key", "")).startswith("record::combination_exclusion"):     # the backend's own long explanation -> one line
        shown["text"] = "Policy-wide rule: not to be used together with another biologic or targeted drug. Applied to every condition."
    return {**shown, "status": it.status, "decision": decision,
            "group": g, "group_label": GROUPS[g]["label"], "blocking": GROUPS[g]["blocking"] and not is_deferred(it.item_json),
            "hidden": is_hidden(it.item_json),
            "card": plain_item.card(it.item_json or {}, [plain_reason(x) for x in reasons], is_deferred(it.item_json)),
            "plain_reasons": [plain_reason(x) for x in reasons]}


def item_sort_key(out: dict):
    """Queue order: open first, then Check against the PDF, Needs a decision, Notes; then record and key."""
    return (out["status"] != "open", GROUPS[out["group"]]["rank"], out["record_id"], out["key"])