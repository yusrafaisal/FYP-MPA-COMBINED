"""Step 7: does the backend give the same answers as Sakina's answer keys?

Run from the FYP-Backend folder, with the venv on (the backend can keep running):
    python -m scripts.parity

What it does (reads the database, saves nothing in it):
  1. Takes every patient the backend loaded, and runs the same check the app runs (Sakina's matcher, same chart,
     same rule record), for the first request (initial) and for the renewal (continuation).
  2. Writes the answers to parity/matcher_results.csv in the format of Sakina's score_matching.py, and runs her
     script on it with her two answer keys (MATCHER_DIR/ra_patient_summary.csv, asthma_patient_summary.csv).
  3. Adds one check her script skips: did the backend pick the same rule record as the key
     (including "NO RULE RECORD")? Differences go to parity/record_mismatches.csv.
"""
import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from app import config
from app.db import SessionLocal
from app.models import Patient, RuleRecord
from app.services import matcher as m

OUT = config.BACKEND_DIR / "parity"
KEYS = [config.MATCHER_DIR / "ra_patient_summary.csv", config.MATCHER_DIR / "asthma_patient_summary.csv"]
# The asthma key writes short record names (xolair__bsc); the record ids say blue_shield_ca.
SHORT_PAYER = {"bsc": "blue_shield_ca"}


def key_record(name: str) -> str | None:
    """Record id from the key, in the backend's form, or None for NO RULE RECORD."""
    if name.upper().startswith("NO RULE"):
        return None
    parts = name.split("__")
    return "__".join(parts[:1] + [SHORT_PAYER.get(parts[1], parts[1])]) if len(parts) >= 2 else name


def same_record(ours: str | None, theirs: str | None) -> bool:
    """Compare drug + payer only (the short key names have no plan part)."""
    if ours is None or theirs is None:
        return ours is theirs
    return ours.split("__")[:2] == theirs.split("__")[:2]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    key = {}
    for k in KEYS:
        if not k.is_file():
            sys.exit(f"Answer key not found: {k}")
        for r in csv.DictReader(open(k, encoding="utf-8")):
            key[r["file"]] = r

    with SessionLocal() as db:
        patients = list(db.scalars(select(Patient)))
        records = {r.record_id: r for r in db.scalars(select(RuleRecord))}

        results, mism, errors, not_in_key = [], [], Counter(), []
        for i, p in enumerate(patients, 1):
            fname = Path(p.source_file.split(":", 1)[-1]).name
            k = key.get(fname)
            if k is None:
                not_in_key.append(fname)
            else:
                theirs = key_record(k["rule_record"])
                if not same_record(p.record_id, theirs):
                    mism.append({"file": fname, "drug": k["drug"], "payer_in_key": k["payer_at_start"],
                                 "key_record": k["rule_record"], "backend_record": p.record_id or "NO RULE RECORD"})
            if not p.record_id:
                continue
            rec = records[p.record_id]
            if rec.source == "upload" and rec.base_id in records:
                rec = records[rec.base_id]     # the answer keys were made from the repo version, so test that one
            for phase in ("initial", "continuation"):
                try:
                    e = m.evaluate(rec.sorted_json, p.chart_json, m.vocab(), phase=phase)
                    decision = e["decision"]
                    why = "; ".join(f"{x['result']}: {x['text'][:60]}" for x in e["outstanding"][:5])
                except ValueError as ex:
                    decision, why = "fail", f"could not evaluate: {ex}"
                    errors[str(ex)[:80]] += 1
                results.append({"file": fname, "request_type": phase, "decision": decision, "failed_criteria": why})
            if i % 50 == 0:
                print(f"  {i} / {len(patients)} patients checked", flush=True)

    res_file = OUT / "matcher_results.csv"
    with open(res_file, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "request_type", "decision", "failed_criteria"])
        w.writeheader()
        w.writerows(results)
    mism_file = OUT / "record_mismatches.csv"
    with open(mism_file, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "drug", "payer_in_key", "key_record", "backend_record"])
        w.writeheader()
        w.writerows(mism)

    print("\n================ 1. Which rule record each patient got ================")
    print(f"patients in the backend: {len(patients)}   in the answer keys: {len(key)}")
    print(f"same record as the key: {len(patients) - len(mism) - len(not_in_key)}   different: {len(mism)}"
          f"   not in the keys: {len(not_in_key)}")
    for (d, kr, br), n in Counter((x["drug"], x["key_record"][:70], x["backend_record"]) for x in mism).most_common():
        print(f"  {n:3}  {d}: key says {kr}  |  backend says {br}")
    missing = set(key) - {Path(p.source_file.split(':', 1)[-1]).name for p in patients}
    if missing:
        print(f"  {len(missing)} key patient(s) not loaded in the backend, e.g. {sorted(missing)[:3]}")
    if errors:
        print("checks that could not run:")
        for msg, n in errors.most_common():
            print(f"  {n:3}  {msg}")

    print("\n================ 2. Answers, scored by Sakina's score_matching.py ================")
    print("(rows where the key says NO RULE RECORD are skipped by her script)")
    subprocess.run([sys.executable, "score_matching.py", str(res_file), *map(str, KEYS)], cwd=config.MATCHER_DIR)
    print(f"\nfiles written: {res_file}\n               {mism_file}")


if __name__ == "__main__":
    main()
