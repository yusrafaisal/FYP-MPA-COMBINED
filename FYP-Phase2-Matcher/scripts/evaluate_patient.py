"""Check one patient against the rule record for their drug + insurer, and print the result tree.

Run from the sakina_matcher folder:
    python scripts/evaluate_patient.py PATIENT.json --practitioners FOLDER_OR_FILE [--phase initial|continuation] [--out result.json]

It finds the drug request in the chart, the insurer on that date, picks the matching sorted record
from normalized/, and evaluates. Nothing is hard-coded per patient or per disease.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from matcher.vocab import Vocab  # noqa: E402
from matcher.engine import evaluate_file  # noqa: E402
from matcher.chart_reader_synthea import load_practitioners  # noqa: E402


def show(n, depth=1):
    pad = "  " * depth
    if n["node_type"] == "criterion":
        print(f"{pad}[{n['result']}] {n['text'][:90]}")
        print(f"{pad}    -> {n['reason_text'][:120]}")
    else:
        print(f"{pad}{'ALL of' if n['operator'] in ('ALL', 'AND') else 'ANY of'}  => {n['result']}")
        for c in n["children"]:
            show(c, depth + 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("patient")
    ap.add_argument("--practitioners", nargs="*", default=[], help="practitionerInformation*.json files or their folder")
    ap.add_argument("--phase", default="initial", choices=["initial", "continuation"])
    ap.add_argument("--sorted", default=os.path.join(ROOT, "normalized"))
    ap.add_argument("--out", help="write the full result JSON here")
    a = ap.parse_args()
    pracs = load_practitioners(a.practitioners) if a.practitioners else {}
    result, err = evaluate_file(a.patient, a.sorted, Vocab(), pracs, a.phase)
    if err:
        print(err)
        return
    print(f"{result['patient_file']}  |  {result['record_id']}  |  {a.phase}  |  judged on {result['as_of']}")
    show(result["tree"])
    print(f"\nOverall: {result['root_result']}   If the doctor signs the attestations: {result['root_result_if_attested']}"
          f"   -> decision: {result['decision'].upper()}")
    if result["outstanding"]:
        print("Outstanding:")
        for o in result["outstanding"]:
            print(f"  - [{o['result']}] {o['text'][:80]}  ({o['reason_code']})")
    if result["manual_review_reasons"]:
        print("Needs manual review because:")
        for m in result["manual_review_reasons"]:
            print(f"  - {m['criterion'][:70]}: {m['why']}")
    if result["notes"]:
        print("\nNotes for the reviewer (where each value came from):")
        for n in result["notes"]:
            print(f"  * [{n['criterion'][:50]}] {n['note']}")
    if a.out:
        json.dump(result, open(a.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("Saved", a.out)


if __name__ == "__main__":
    main()
