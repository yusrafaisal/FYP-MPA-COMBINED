"""Coverage report: which rule conditions did your sample patients actually test?

What it does, in plain words
  The matcher can save a full result for every patient (run_matcher.py --json-dir results_json).
  Each result lists every criterion (one requirement from the policy) and what happened to it:
  Met, Not Met, Missing, Unclear or Not Applicable.
  This script counts those outcomes over ALL patients, per rule record and per criterion, and flags:
    - NEVER FAILED     : no patient ever failed it, so the "fail" path was never tested
    - NEVER PASSED     : no patient ever passed it, so the "pass" path was never tested
    - NEVER REACHED    : no patient was checked against it at all
    - ALWAYS OPEN      : always Missing/Unclear, so it never gives an automatic answer
  It also prints, per check type, every kind of answer the matcher gave (reason codes), so you can see
  which branches of the code were never used.

Run (from the sakina_matcher folder):
    python scripts/run_matcher.py PATIENT_FOLDER --out matcher_results.csv --json-dir results_json
    python scripts/coverage_report.py results_json --out coverage_report.csv

No API, no internet. Only reads files.
"""
import argparse, collections, csv, glob, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTCOMES = ["Met", "Not Met", "Missing", "Unclear", "Not Applicable"]


def leaves(node, out):
    if node.get("node_type") == "criterion":
        out.append(node)
    for c in node.get("children") or []:
        leaves(c, out)


def sorted_criteria(folder):
    """Every in-scope (RA / asthma, medically necessary) criterion of every sorted record."""
    allc = {}
    for f in sorted(glob.glob(os.path.join(folder, "*.json"))):
        if os.path.basename(f) == "manual_fixes.json":
            continue
        rec = json.load(open(f, encoding="utf-8"))
        if "indications" not in rec:
            continue
        rid = rec["record_id"]
        for ind in rec["indications"]:
            for st in ind["criteria_sets"]:
                if not st.get("in_scope"):
                    continue
                ls = []
                leaves(st["root"], ls)
                for lf in ls:
                    allc[(rid, lf["key"])] = {"check": lf["check"], "text": lf["text"][:110],
                                              "applies_when": lf.get("applies_when")}
    return allc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json_dir", help="the folder written by run_matcher.py --json-dir")
    ap.add_argument("--sorted", default=os.path.join(ROOT, "normalized"))
    ap.add_argument("--out", default="coverage_report.csv")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.json_dir, "*.json")))
    if not files:
        sys.exit(f"no result files in {a.json_dir}")
    stats = collections.defaultdict(lambda: collections.Counter())
    reasons = collections.defaultdict(lambda: collections.Counter())
    patients_per_record = collections.defaultdict(set)
    for f in files:
        r = json.load(open(f, encoding="utf-8"))
        rid = r["record_id"]
        patients_per_record[rid].add(r["patient_id"])
        ls = []
        leaves(r["tree"], ls)
        for lf in ls:
            stats[(rid, lf["key"])][lf["result"]] += 1
            reasons[lf["check"]][(lf["result"], lf.get("reason_code"))] += 1

    crit = sorted_criteria(a.sorted)
    rows, flags = [], collections.Counter()
    for (rid, key), info in sorted(crit.items()):
        c = stats.get((rid, key), collections.Counter())
        n = sum(c.values())
        flag = []
        if rid not in patients_per_record:
            flag.append("RECORD NEVER USED")
        elif n == 0:
            flag.append("NEVER REACHED")
        else:
            decided = c["Met"] + c["Not Met"]
            if c["Not Met"] == 0 and info["check"] != "other":
                flag.append("NEVER FAILED")
            if c["Met"] == 0:
                flag.append("NEVER PASSED")
            if decided == 0:
                flag.append("ALWAYS OPEN")
        for fl in flag:
            flags[fl] += 1
        rows.append({"record": rid, "check": info["check"], "criterion": key.split("|", 3)[-1][:60],
                     "phase": key.split("|")[2], "patients": n, **{o: c[o] for o in OUTCOMES},
                     "flags": "; ".join(flag), "text": info["text"]})
    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"{len(files)} result files, {len(crit)} in-scope criteria in the sorted records.\n")
    print("Records and how many patients reached them:")
    for rid in sorted({k[0] for k in crit}):
        print(f"  {rid:44} {len(patients_per_record.get(rid, ())):4} patients")
    print("\nFlag totals (a criterion can have more than one):")
    for k, v in flags.most_common():
        print(f"  {k:18} {v}")
    print("\nAnswers the matcher gave, per check type  (result / reason code : count)")
    for chk in sorted(reasons):
        parts = ", ".join(f"{res}/{rc}:{n}" for (res, rc), n in reasons[chk].most_common())
        print(f"  {chk:22} {parts}")
    print(f"\nFull table: {a.out}   (sort by the 'flags' column; start with NEVER FAILED and ALWAYS OPEN)")


if __name__ == "__main__":
    main()
