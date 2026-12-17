"""Score the chart-matching agent against the answer keys.

Your matcher writes one CSV (matcher_results.csv) with these columns:
    file           patient JSON file name (same as in the answer key)
    request_type   initial  or  continuation
    decision       pass  or  fail  or  manual review   (the matcher's final answer for that rule record)
    failed_criteria  optional: short reasons, separated by ';'

Run from the EMR_synthetic folder:
    python score_matching.py matcher_results.csv ra_patient_summary.csv asthma_patient_summary.csv

Three answers are possible, for both the key and the matcher:
    pass            every criterion is clearly met
    fail            something is clearly not met (or the chart has no data for it)
    manual review   the policy leaves something undefined, or the chart cannot show it, so a person must decide
The score reports them separately, so a clear rule is never mixed up with a manual-review one.

Rows marked NO RULE RECORD in the answer key are skipped.
"""
import csv, sys
from collections import Counter


def label(text):
    t = (text or "").strip()
    if t == "pass":
        return "pass"
    if t.upper().startswith("MANUAL REVIEW"):
        return "manual review"
    return "fail"


results_file, *keys = sys.argv[1:]
key = {}
for k in keys:
    for r in csv.DictReader(open(k, encoding="utf-8")):
        if not r["rule_record"].startswith("NO RULE"):
            key[r["file"]] = r

conf = Counter()          # (request_type, truth, predicted)
by_record = Counter()     # (record, agreed?)
wrong = []
for r in csv.DictReader(open(results_file, encoding="utf-8")):
    k = key.get(r["file"])
    if not k:
        continue
    rt = r["request_type"].strip().lower()
    truth_txt = k["expected"] if rt == "initial" else k["expected_continuation"]
    truth = label(truth_txt)
    pred = (r["decision"] or "").strip().lower() or "fail"
    conf[(rt, truth, pred)] += 1
    by_record[(k["rule_record"], truth == pred)] += 1
    if truth != pred:
        wrong.append((r["file"][:40], k["rule_record"], rt, truth_txt[:70], pred, r.get("failed_criteria", "")[:70]))

for rt in ("initial", "continuation"):
    n = sum(v for (t, _, _), v in conf.items() if t == rt)
    if not n:
        continue
    c = lambda a, b: conf[(rt, a, b)]
    key_pass = sum(c("pass", p) for p in ("pass", "fail", "manual review"))
    key_fail = sum(c("fail", p) for p in ("pass", "fail", "manual review"))
    key_man = sum(c("manual review", p) for p in ("pass", "fail", "manual review"))
    agree = c("pass", "pass") + c("fail", "fail") + c("manual review", "manual review")
    print(f"\n{rt.upper()}  ({n} patients)   answer key says: {key_pass} pass, {key_fail} fail, {key_man} manual review")
    print(f"  exact agreement (all three answers)   {agree}/{n} = {agree / n:.1%}")
    print("  --- clear rules (key says pass or fail) ---")
    print(f"  fails caught       {c('fail', 'fail')}/{key_fail}   (missed fails = a PA that would be denied)")
    print(f"  passes recognised  {c('pass', 'pass')}/{key_pass}")
    print(f"  wrong auto answer  {c('fail', 'pass') + c('pass', 'fail')}   (fail->pass {c('fail', 'pass')}, pass->fail {c('pass', 'fail')})")
    print(f"  sent to a person although the key was clear: {c('pass', 'manual review') + c('fail', 'manual review')}")
    print("  --- manual-review rules (key says manual review) ---")
    print(f"  matcher also says manual review   {c('manual review', 'manual review')}/{key_man}")
    print(f"  matcher decided on its own        {c('manual review', 'pass') + c('manual review', 'fail')}   (should be 0)")

print("\nper rule record (agreed / total):")
for rec in sorted({r for r, _ in by_record}):
    ok, bad = by_record[(rec, True)], by_record[(rec, False)]
    print(f"  {rec:40} {ok}/{ok + bad}")

if wrong:
    print("\nmismatches:")
    for w in wrong:
        print("  " + " | ".join(w))
missing = set(key) - {r["file"] for r in csv.DictReader(open(results_file, encoding="utf-8"))}
if missing:
    print(f"\n{len(missing)} answer-key patients have no matcher result yet.")
