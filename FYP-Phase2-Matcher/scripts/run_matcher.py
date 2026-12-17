"""Run the matcher on every patient in a folder and write one results spreadsheet (CSV).

Each patient gets two rows: the first request (initial) and the renewal (continuation).
The CSV has the columns score_matching.py expects (file, request_type, decision, failed_criteria),
plus a few extra columns to help you read the results.

Run from the sakina_matcher folder:
    python scripts/run_matcher.py PATIENT_FOLDER [--out matcher_results.csv] [--json-dir results_json]

PATIENT_FOLDER is the unzipped Synthea output folder (the one with the patient .json files).
The practitioner files (practitionerInformation*.json) are picked up from the same folder
unless you point to them with --practitioners.
No API is used.
"""
import argparse
import csv
import glob
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from matcher.vocab import Vocab  # noqa: E402
from matcher.engine import evaluate_file  # noqa: E402
from matcher.chart_reader_synthea import read_chart, load_practitioners  # noqa: E402

COLUMNS = ["file", "request_type", "decision", "failed_criteria",
           "record_id", "as_of", "root_result", "root_result_if_attested", "missing_or_unclear", "manual_review_reasons", "notes", "error"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="folder with the Synthea patient .json files")
    ap.add_argument("--practitioners", nargs="*", help="practitionerInformation files or folder (default: same folder)")
    ap.add_argument("--sorted", default=os.path.join(ROOT, "normalized"), help="sorted rule records folder")
    ap.add_argument("--out", default="matcher_results.csv")
    ap.add_argument("--json-dir", help="also save the full result of every patient as JSON here")
    a = ap.parse_args()

    pracs = load_practitioners(a.practitioners or [a.folder])
    vocab = Vocab()
    files = sorted(f for f in glob.glob(os.path.join(a.folder, "*.json")) if "Information" not in os.path.basename(f))
    if a.json_dir:
        os.makedirs(a.json_dir, exist_ok=True)

    rows, tally = [], Counter()
    for i, path in enumerate(files, 1):
        name = os.path.basename(path)
        print(f"[{i}/{len(files)}] {name}", flush=True)
        try:
            chart = read_chart(path, pracs)          # read the big file once, reuse for both phases
        except Exception as e:                       # a broken file should not stop the batch
            rows.append({"file": name, "request_type": "initial", "decision": "", "error": f"could not read: {e}"})
            tally["unreadable"] += 1
            continue
        for phase in ("initial", "continuation"):
            try:
                res, err = evaluate_file(path, a.sorted, vocab, pracs, phase, reader=lambda p, pr: chart)
            except Exception as e:
                res, err = None, f"matcher error: {e}"
            if err:
                rows.append({"file": name, "request_type": phase, "decision": "", "error": err})
                tally[f"skipped: {err}"] += 1
                continue
            outstanding = res["outstanding"]
            failed = [o["text"][:80] for o in outstanding if o["result"] == "Not Met"]
            open_ = [o["text"][:60] for o in outstanding if o["result"] in ("Missing", "Unclear")
                     and o["reason_code"] != "ATTESTATION_REQUIRED"]
            rows.append({"file": name, "request_type": phase, "decision": res["decision"],
                         "failed_criteria": "; ".join(failed + [f"(missing) {t}" for t in open_]),
                         "record_id": res["record_id"], "as_of": res["as_of"],
                         "root_result": res["root_result"], "root_result_if_attested": res["root_result_if_attested"],
                         "missing_or_unclear": len(open_), "error": "",
                         "manual_review_reasons": " | ".join(m["why"][:160] for m in res["manual_review_reasons"]),
                         "notes": " | ".join(sorted({n["note"][:200] for n in res["notes"]}))})
            tally[f"{phase} {res['decision']}"] += 1
            if a.json_dir:
                out = os.path.join(a.json_dir, f"{os.path.splitext(name)[0]}.{phase}.json")
                json.dump(res, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    print(f"\nWrote {a.out} ({len(rows)} rows from {len(files)} patient files)")
    for k, v in sorted(tally.items()):
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
