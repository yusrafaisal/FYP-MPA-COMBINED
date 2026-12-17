"""Reviewer corrections (SDS 4.1.2 steps 10 and 11, FR-KB-12, FR-KB-13). Decided with Hamayel, Dec 2026.

How it works:
  1. On a review item the KB reviewer picks Correct, the right check type, and fills in its details
     (age number, drug list, months). check_details() turns those into the same params Sakina's sorter writes,
     and refuses anything incomplete, so a corrected line always has what its check type needs (FR-KB-05).
  2. While the reviewer works, the record does not change. The correction waits on the review item.
  3. When the record is approved and it has corrections, make_version() copies the record, applies every
     correction to its requirement, adds a review block (who, when, what changed from and to) and saves the copy
     as the NEXT version. That version is the one patient checks use. The version that was reviewed is kept
     unchanged, so you can always see what the AI / the repo had and what the person changed.

Only these check types can be corrected for now (the others need more details than a simple form gives):
  age, prior_therapy, current_therapy, no_concurrent_drug  (need details)
  attestation, other                                          (need no details)
Months are turned into days as 30 days per month, the same rule Sakina's sorter uses.
"""
import copy

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models import ReviewItem, RuleRecord
from ..timeutil import iso, now
from . import records as rsvc

NEED_DETAILS = ("age", "prior_therapy", "current_therapy", "no_concurrent_drug")
NO_DETAILS = ("attestation", "other")
CORRECTABLE = NEED_DETAILS + NO_DETAILS
DAYS_PER_MONTH = 30     # same as Sakina's sorter (scripts/sort_criteria.py)
AGE_OPS = {"gte": "at least", "gt": "older than", "lte": "at most", "lt": "younger than"}


def _bad(message: str):
    raise ApiError(400, "BAD_CORRECTION", message)


def _drug_lookup():
    """lower-case name -> ingredient, and lower-case class -> (class, [ingredients]), from Sakina's vocab."""
    from .matcher import vocab
    v = vocab().v
    names = {}
    for ing, d in v["drugs"].items():
        names[ing.lower()] = ing
        names[ing.lower().replace("_", " ")] = ing
        for n in d.get("names") or []:
            names[n.lower()] = ing
    classes = {c.lower(): (c, list(members)) for c, members in v["classes"].items()}
    classes.update({c.lower().replace("_", " "): (c, list(members)) for c, members in v["classes"].items()})
    return names, classes


def _drugs(raw) -> tuple[list[str], list[str]]:
    """Drug names, brand names or class names (e.g. 'Humira', 'adalimumab', 'TNF_inhibitors') -> (ingredients, classes)."""
    if isinstance(raw, str):
        raw = raw.replace(";", ",").split(",")
    entries = [str(x).strip() for x in raw or [] if str(x).strip()]
    if not entries:
        _bad("Add at least one drug.")
    names, classes = _drug_lookup()
    drugs, cls, unknown = [], [], []
    for e in entries:
        k = e.lower()
        if k in names:
            drugs.append(names[k])
        elif k in classes:
            cls.append(classes[k][0])
            drugs.extend(classes[k][1])
        else:
            unknown.append(e)
    if unknown:
        _bad(f"Not a drug the matcher knows: {', '.join(unknown)}. Use the ingredient or brand name (e.g. adalimumab or "
             "Humira) or a drug class from the list.")
    return list(dict.fromkeys(drugs)), list(dict.fromkeys(cls))


def _whole(value, what: str, low: int, high: int, allow_empty=False) -> int | None:
    if value in (None, "") and allow_empty:
        return None
    if value in (None, ""):
        _bad(f"Fill in: {what}.")
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        _bad(f"{what} must be a whole number.")
    if not low <= n <= high:
        _bad(f"{what} must be between {low} and {high}.")
    return n


def check_details(check: str, details: dict | None) -> dict:
    """The reviewer's details -> the params the matcher reads. Refuses anything incomplete."""
    d = details or {}
    if check not in CORRECTABLE:
        _bad(f"'{check}' can't be corrected here yet (it needs more details than this form has). "
             f"Pick one of: {', '.join(CORRECTABLE)}, or approve it so a person handles it at request time.")
    if check in NO_DETAILS:
        return {}
    if check == "age":
        op = d.get("op") or "gte"
        if op not in AGE_OPS:
            _bad("Age rule must be one of: " + ", ".join(AGE_OPS))
        return {"op": op, "value": _whole(d.get("value"), "Age", 0, 120), "unit": "years"}
    drugs, classes = _drugs(d.get("drugs"))
    if check == "no_concurrent_drug":
        return {"drugs": drugs, "drug_classes": classes}
    months = _whole(d.get("months"), "Months", 1, 120, allow_empty=True)
    days = months * DAYS_PER_MONTH if months else None
    if check == "prior_therapy":
        return {"drugs": drugs, "drug_classes": classes, "min_count": _whole(d.get("min_count") or 1, "Number of drugs", 1, 10),
                "min_days": days, "at_max_dose": False, "lookback_days": None,
                "intolerance_counts": bool(d.get("intolerance_counts"))}
    # current_therapy
    return {"drugs": drugs, "drug_classes": classes, "min_days": days,
            "before_request_only": bool(d.get("established")), "waiver_if_intolerant": False}


def leaf_keys(record: RuleRecord) -> set[str]:
    return {lf["key"] for ind in record.sorted_json["indications"] for cs in ind["criteria_sets"]
            for lf in rsvc.leaves(cs["root"])}


# ------------------------------------------------------------------ approval: a new version with the corrections in it
def _review_block(items: list[ReviewItem], record: RuleRecord, user) -> dict:
    out = []
    for it in sorted(items, key=lambda i: i.criterion_key):
        if it.status != "decided":
            continue
        j = it.item_json or {}
        row = {"item_id": it.item_id, "key": it.criterion_key, "text": j.get("text"), "decision": it.decision,
               "note": it.note or "", "reviewer": it.reviewer, "decided_at": iso(it.decided_at)}
        if it.decision == "correct":
            row.update(from_check=j.get("check"), from_params=j.get("params"),
                       to_check=it.corrected_check, to_params=it.corrected_params)
        out.append(row)
    return {"based_on": record.record_id, "approved_by": user.username, "approved_at": iso(now()), "decisions": out}


def make_version(db: Session, record: RuleRecord, items: list[ReviewItem], user) -> RuleRecord:
    """Copy `record`, apply every Correct decision, and save it as the next version (status active)."""
    fixes = {it.criterion_key: it for it in items if it.status == "decided" and it.decision == "correct"}
    rec = copy.deepcopy(record.sorted_json)
    base = record.base_id or rsvc.base_of(record.record_id)
    version = max(v or 1 for v in db.scalars(select(RuleRecord.version).where(RuleRecord.base_id == base))) + 1
    record_id = f"{base}__v{version}"
    applied = 0
    for ind in rec["indications"]:
        for cs in ind["criteria_sets"]:
            for lf in rsvc.leaves(cs["root"]):
                it = fixes.get(lf["key"])
                if not it:
                    continue
                lf["corrected"] = {"by": it.reviewer, "at": iso(it.decided_at), "note": it.note or "", "item_id": it.item_id,
                                   "from_record": record.record_id, "from_check": lf.get("check"), "from_params": lf.get("params")}
                lf["check"], lf["params"] = it.corrected_check, it.corrected_params or {}
                lf["needs_review"], lf["review_reasons"] = False, []
                applied += 1
    if applied != len(fixes):
        raise ApiError(409, "CORRECTION_NOT_APPLIED",
                       f"{len(fixes) - applied} correction(s) don't match a requirement in {record.record_id}.")
    rec["record_id"], rec["status"] = record_id, "active"
    rec["review"] = _review_block(items, record, user)
    detail, _ = rsvc.build(record_id, rec, record.original_json, record.pdf_path)
    new = RuleRecord(record_id=record_id, drug=record.drug, requested_ingredient=record.requested_ingredient,
                     payer=record.payer, plan_type=record.plan_type, status="active", original_json=record.original_json,
                     sorted_json=rec, sorted_sha256=rsvc.sha256_bytes(rec), detail_json=detail, pdf_path=record.pdf_path,
                     base_id=base, version=version, in_use=False, source="review", run_id=record.run_id,
                     approved_by=user.username, approved_at=now())
    db.add(new)
    record.approved_into = record_id
    db.flush()
    return new
