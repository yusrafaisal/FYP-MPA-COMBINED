"""Compare two rule records on the same patients, using your running backend.

What it does (no OpenAI, no cost):
  1. logs in to the backend (http://localhost:8000) as a clinic user
  2. finds the patients whose policy is OLD_ID (Claude's record)
  3. runs the matcher for each patient twice: once with OLD_ID, once with NEW_ID
  4. prints how often the overall answer is the same, and for every patient that differs,
     the criteria that are still open (Not Met / Missing / Unclear) under each record

It prints criterion wording and results only: no patient names or chart data.
Each run is saved by the backend as a normal evaluation, so it appears in the patient's history.

Run from anywhere:
    python compare_records.py
To score a record against the answer keys (Sakina's score_matching.py), also write matcher_results.csv:
    python compare_records.py --new xolair__cigna__commercial__v5 --csv matcher_results.csv
    (add  --csv-of old  to write the same file for the OLD record, so you can score Claude's record the same way)
    The CSV holds patient FILE NAMES: keep it on your computer, never paste it in a chat or commit it.
Optional:
    python compare_records.py --old xolair__cigna__commercial --new xolair__cigna__commercial__v2 --limit 40
Password: the demo password (default demo123). If you changed it:  set DEMO_PASSWORD=yourvalue   (PowerShell: $env:DEMO_PASSWORD="yourvalue")
"""
import argparse
import http.cookiejar
import json
import os
import urllib.error
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://localhost:8000")
ap.add_argument("--user", default="ayesha")
ap.add_argument("--old", default="xolair__cigna__commercial")
ap.add_argument("--new", default="xolair__cigna__commercial__v2")
ap.add_argument("--phase", default="initial", choices=["initial", "continuation"])
ap.add_argument("--csv", default="", help="also write this CSV (columns: file, request_type, decision, failed_criteria) for score_matching.py")
ap.add_argument("--csv-of", default="new", choices=["old", "new"], help="which record the CSV is about (default new)")
ap.add_argument("--limit", type=int, default=0, help="only the first N patients (0 = all)")
a = ap.parse_args()

jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(method, path, body=None):
    req = urllib.request.Request(a.url + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with op.open(req) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, {"message": str(e)}


st, out = call("POST", "/auth/login", {"username": a.user, "password": os.environ.get("DEMO_PASSWORD", "demo123")})
if st != 200:
    raise SystemExit(f"Login failed ({st}): {out}")

st, recs = call("GET", "/rule-records")
ids = {r.get("record_id") for r in (recs.get("items") if isinstance(recs, dict) else recs) or []}
for rid in (a.old, a.new):
    if rid not in ids:
        print(f"WARNING: '{rid}' is not in the backend's record list. Records it knows containing 'xolair':",
              sorted(i for i in ids if i and "xolair" in i))
        raise SystemExit(1)

st, pats = call("GET", "/patients")
mine = [p for p in pats["items"] if p.get("record_id") == a.old or (p.get("summary") or {}).get("record_id") == a.old]
if not mine:   # field names can differ; fall back to a search on the record id
    st, pats = call("GET", "/patients?q=" + a.old)
    mine = pats["items"]
if a.limit:
    mine = mine[:a.limit]
print(f"{len(mine)} patients on {a.old}. Running both records for each ({a.phase} phase)...\n")


def run(pid, rid):
    st, r = call("POST", "/evaluations", {"patient_id": pid, "record_id": rid, "therapy_phase": a.phase})
    return r if st == 201 else {"error": f"{st}: {r.get('message') or r}"}


same, diff, errors = 0, [], 0
for p in mine:
    pid = p.get("patient_id") or p.get("id")
    o, n = run(pid, a.old), run(pid, a.new)
    if "error" in o or "error" in n:
        errors += 1
        print(f"  {pid}: could not run - old: {o.get('error', 'ok')} | new: {n.get('error', 'ok')}")
        continue
    if (o["decision"], o["root_result_if_attested"]) == (n["decision"], n["root_result_if_attested"]):
        same += 1
    else:
        diff.append((pid, o, n))

print(f"Same overall answer: {same}   Different: {len(diff)}   Could not run: {errors}\n")
for pid, o, n in diff:
    print(f"--- {pid}: old = {o['decision']} ({o['root_result_if_attested']}), new = {n['decision']} ({n['root_result_if_attested']})")
    for label, r in (("OLD", o), ("NEW", n)):
        for it in r.get("outstanding", []):
            print(f"   {label} {it['result']:<8} {it['text'][:95]}")
    print()
if not diff and not errors:
    print("Both records give the same overall answer for every patient.")


if a.csv:
    import csv
    rid = a.new if a.csv_of == "new" else a.old
    print(f"\nWriting {a.csv} for record {rid} (both phases)...")
    rows, bad = [], 0
    for p in mine:
        pid = p.get("patient_id") or p.get("id")
        for phase in ("initial", "continuation"):
            st, r = call("POST", "/evaluations", {"patient_id": pid, "record_id": rid, "therapy_phase": phase})
            if st != 201 or not r.get("patient_file"):
                bad += 1
                print(f"  {pid} ({phase}): skipped - {st}: {r.get('message') or 'no patient_file in the answer'}")
                continue
            out_ = r.get("outstanding", [])      # same wording as Sakina's run_matcher.py
            failed = [it["text"][:80] for it in out_ if it.get("result") == "Not Met"]
            open_ = [it["text"][:60] for it in out_ if it.get("result") in ("Missing", "Unclear") and it.get("reason_code") != "ATTESTATION_REQUIRED"]
            failed = "; ".join(failed + [f"(missing) {t}" for t in open_])
            rows.append({"file": r["patient_file"], "request_type": phase, "decision": r["decision"], "failed_criteria": failed})
    with open(a.csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "request_type", "decision", "failed_criteria"])
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows ({bad} skipped). Score it from the matcher folder:\n"
          f"    python score_matching.py {a.csv} ra_patient_summary.csv asthma_patient_summary.csv")
