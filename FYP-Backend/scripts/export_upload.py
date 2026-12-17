"""Collect everything about one policy upload into one file, to check how well the extraction worked.

Run from the FYP-Backend folder (the backend can keep running):
    python -m scripts.export_upload                 the latest upload
    python -m scripts.export_upload run-abc123...   a specific run
Writes parity/upload_<record id or run id>.json and prints a short summary. Reads the database, changes nothing.
"""
import json
import os
import sys

from sqlalchemy import select

from app import config
from app.db import SessionLocal
from app.models import ReviewItem, RuleRecord, Run
from app.services.records import leaves


def tree_summary(r):
    out = []
    for ind in r.sorted_json["indications"]:
        for cs in ind["criteria_sets"]:
            ls = list(leaves(cs["root"]))
            out.append({"indication": ind["indication_name"], "disease": ind.get("disease"), "tier": cs["tier"],
                        "phase": cs["therapy_phase"], "in_scope": cs["in_scope"], "criteria": len(ls),
                        "checks": sorted(l["check"] for l in ls)})
    return out


def main() -> None:
    with SessionLocal() as db:
        if len(sys.argv) > 1:
            run = db.get(Run, sys.argv[1])
        else:
            run = db.scalars(select(Run).order_by(Run.created_at.desc())).first()
        if run is None:
            sys.exit("No upload run found.")
        rec = db.get(RuleRecord, run.record_id) if run.record_id else None
        repo = db.get(RuleRecord, rec.base_id) if rec and rec.base_id and rec.base_id != rec.record_id else None
        items = list(db.scalars(select(ReviewItem).where(ReviewItem.record_id == rec.record_id))) if rec else []
        report = {
            "run": {"run_id": run.run_id, "status": run.status, "step": run.step, "error": run.error, "mode": run.mode,
                    "cost_usd": run.cost_usd, "payer": run.payer, "drug": run.drug, "filename": run.filename,
                    "log": (run.log or "").splitlines()},
            "settings": {"OPENAI_MODEL": os.environ.get("OPENAI_MODEL"), "AI_REVIEW": config.AI_REVIEW,
                         "FIX_ROUNDS": config.FIX_ROUNDS, "MAX_SPEND_USD": os.environ.get("MAX_SPEND_USD")},
            "record": None if rec is None else {
                "record_id": rec.record_id, "version": rec.version, "in_use": rec.in_use, "status": rec.status,
                "summary": tree_summary(rec), "original_json": rec.original_json, "sorted_json": rec.sorted_json},
            "repo_version_for_comparison": None if repo is None else {"record_id": repo.record_id, "summary": tree_summary(repo)},
            "review_items": [{**it.item_json, "status": it.status} for it in items],
        }
    out = config.BACKEND_DIR / "parity" / f"upload_{run.record_id or run.run_id}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")

    print(f"run {run.run_id}: {run.status}  cost ${run.cost_usd or 0:.4f}")
    print(f"  {run.step}" + (f"\n  error: {run.error}" if run.error else ""))
    if rec:
        print(f"record {rec.record_id}: {len(report['record']['summary'])} criteria set(s), {len(items)} review item(s)")
        for s in report["record"]["summary"]:
            if s["in_scope"]:
                print(f"  in scope: {s['indication']} / {s['phase']}: {s['criteria']} criteria")
    print(f"\nfile written: {out}\nAttach that file in the chat.")


if __name__ == "__main__":
    main()