import json, glob, sys, collections
from datetime import date

folder = sys.argv[1]
lengths, missing, files = collections.Counter(), 0, 0
for f in glob.glob(folder + "/*.json"):
    if "practitioner" in f.lower() or "hospital" in f.lower():
        continue
    b = json.load(open(f, encoding="utf-8"))
    files += 1
    for e in b.get("entry", []):
        r = e["resource"]
        if r["resourceType"] != "MedicationRequest":
            continue
        codes = [c.get("code") for c in (r.get("medicationCodeableConcept") or {}).get("coding", [])]
        if "312615" not in codes:
            continue
        v = (r.get("dispenseRequest") or {}).get("validityPeriod") or {}
        if v.get("start") and v.get("end"):
            n = (date.fromisoformat(v["end"][:10]) - date.fromisoformat(v["start"][:10])).days
            lengths[n] += 1
        else:
            missing += 1
print("patient files:", files)
print("prednisone orders with a start and end date, by length in days:", dict(sorted(lengths.items())))
print("prednisone orders with no end date:", missing)