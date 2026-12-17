"""Build the KB reviewer sample data: record details, review items, policy PDFs.

Usage (from the maria_ui folder):
    python scripts/make_review_data.py --matcher ../sakina_matcher --repo <path to FYP repo>

Reads Sakina's sorted records (check types, review flags) and the original rule
records in the FYP repo (policy number, section and page of each criterion).
Writes:
    public/mock/records/<record_id>.json   one file per record (the record viewer)
    public/mock/review_items.json          every criterion flagged for a person
    public/policies/<record_id>.pdf        the payer PDF, so "Open PDF at page" works
    src/mock/import_lookup.json            drug names and payer names for Import patient
The records hold no quoted policy text, only section and page, so none is invented here.
"""
import argparse
import glob
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
PAYER_FOLDER = {"uhc": "UHC", "cigna": "Cigna", "humana": "Humana", "blue_shield_ca": "Blue-Shield", "bsca": "Blue-Shield"}


def leaves(node):
    if node["node_type"] == "criterion":
        yield node
    else:
        for c in node.get("children", []):
            yield from leaves(c)


def original_sources(orig):
    """criterion_id -> list of (description, source) per (indication, tier, phase)."""
    out = {}
    for ind in orig.get("indications", []):
        for cs in ind.get("criteria_sets", []):
            k = (ind.get("indication_id"), cs.get("tier"), cs.get("therapy_phase"))
            for lf in leaves(cs["root"]):
                out.setdefault(k + (lf.get("criterion_id"),), []).append(
                    (lf.get("description") or "", lf.get("source") or {}, lf.get("criticality")))
    return out


def find_pdf(repo, orig, record_id):
    payer = record_id.split("__")[1]
    folder = os.path.join(repo, "drug-payer_policies", PAYER_FOLDER.get(payer, ""))
    base = os.path.basename((orig.get("policy_source") or {}).get("pdf_path", "").replace("\\", "/"))
    if base and os.path.exists(os.path.join(folder, base)):
        return os.path.join(folder, base)
    stem = record_id.split("__")[0].split("_")[0][:5]  # cimzi, orenc, simpo, tezsp, xolai
    hits = [p for p in glob.glob(os.path.join(folder, "*.pdf")) if os.path.basename(p).lower().startswith(stem[:4])]
    return hits[0] if len(hits) == 1 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matcher", required=True)
    ap.add_argument("--repo", required=True, help="path to the FYP---Medical-Prior-Authorization repo")
    args = ap.parse_args()
    rec_dir = os.path.join(ROOT, "public", "mock", "records")
    pdf_dir = os.path.join(ROOT, "public", "policies")
    os.makedirs(rec_dir, exist_ok=True)
    os.makedirs(pdf_dir, exist_ok=True)
    vocab = json.load(open(os.path.join(args.matcher, "vocab", "vocab.json"), encoding="utf-8"))

    items, lookup_records, no_pdf = [], [], []
    for path in sorted(glob.glob(os.path.join(args.matcher, "normalized", "*__*.json"))):
        rec = json.load(open(path, encoding="utf-8"))
        rid = rec["record_id"]
        fixed = os.path.join(args.matcher, "record_fixes", rid + ".json")  # Sakina's corrected copy wins
        orig = json.load(open(fixed if os.path.exists(fixed) else os.path.join(args.repo, rec["source_file"]), encoding="utf-8"))
        srcs = original_sources(orig)
        pdf = find_pdf(args.repo, orig, rid)
        pdf_url = None
        if pdf:
            shutil.copyfile(pdf, os.path.join(pdf_dir, rid + ".pdf"))
            pdf_url = f"/policies/{rid}.pdf"
        else:
            no_pdf.append(rid)
        ps = orig.get("policy_source") or {}

        indications = []
        for ind in rec["indications"]:
            sets = []
            for cs in ind["criteria_sets"]:
                def slim(n):
                    if n["node_type"] == "group":
                        return {"node_type": "group", "operator": n["operator"], "label": n.get("label"),
                                "children": [slim(c) for c in n["children"]]}
                    cands = srcs.get((ind["indication_id"], cs["tier"], cs["therapy_phase"], n["criterion_id"]), [])
                    match = next((c for c in cands if c[0] == n["text"]), cands[0] if cands else ("", {}, None))
                    src = match[1]
                    leaf = {"node_type": "criterion", "key": n["key"], "criterion_id": n["criterion_id"], "text": n["text"],
                            "check": n["check"], "params": n.get("params"), "notes": n.get("notes", []),
                            "needs_review": n.get("needs_review", False), "review_reasons": n.get("review_reasons", []),
                            "criticality": match[2],
                            "source": {"section": src.get("section"), "page": src.get("page"), "policy": src.get("policy")}}
                    if leaf["needs_review"]:
                        items.append({
                            "item_id": f"rv-{len(items) + 1:04d}",
                            "record_id": rid, "drug": rec["drug"], "payer": rec["payer"],
                            "key": n["key"], "criterion_id": n["criterion_id"], "text": n["text"],
                            "check": n["check"], "params": n.get("params"), "notes": n.get("notes", []),
                            "reasons": n.get("review_reasons", []), "in_scope": n.get("in_scope", False),
                            "indication_name": ind["indication_name"], "tier": cs["tier"], "phase": cs["therapy_phase"],
                            "source": leaf["source"], "pdf_url": pdf_url,
                            "status": "open", "decision": None,
                        })
                    return leaf
                sets.append({"tier": cs["tier"], "therapy_phase": cs["therapy_phase"], "in_scope": cs.get("in_scope", False),
                             "root": slim(cs["root"])})
            indications.append({"indication_id": ind["indication_id"], "indication_name": ind["indication_name"],
                                "disease": ind.get("disease"), "icd10_codes": ind.get("icd10_codes", []), "criteria_sets": sets})

        detail = {
            "record_id": rid, "drug": rec["drug"], "requested_ingredient": rec.get("requested_ingredient"),
            "payer": rec["payer"], "plan_type": rid.split("__")[-1].replace("_", " ").title(), "status": rec["status"],
            "policy": {"policy_number": ps.get("policy_number"), "effective_date": ps.get("effective_date"),
                       "retrieved_date": ps.get("retrieved_date"), "document_sha256": ps.get("document_sha256")},
            "pdf_url": pdf_url, "review_note": (orig.get("review") or {}).get("notes"),
            "indications": indications,
        }
        json.dump(detail, open(os.path.join(rec_dir, rid + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
        lookup_records.append({"record_id": rid, "drug": rec["drug"], "ingredient": rec.get("requested_ingredient"),
                               "payer_slug": rid.split("__")[1], "plan": rid.split("__")[-1]})

    json.dump(items, open(os.path.join(ROOT, "public", "mock", "review_items.json"), "w", encoding="utf-8"), ensure_ascii=False)

    # Drugs we hold a policy for: those with a rule record, plus the atopic dermatitis
    # drugs whose payer PDFs are in the repo (records not made yet)
    ingredients = {r["ingredient"] for r in lookup_records} | {
        i for i in ("dupilumab", "tralokinumab", "abrocitinib", "lebrikizumab") if i in vocab["drugs"]}
    lookup = {
        "records": lookup_records,
        "drug_names": {i: (vocab["drugs"].get(i, {}).get("names") or [i]) for i in ingredients},
        "payers": {k: v for k, v in vocab["payers"].items() if not k.startswith("_")},
        # vocab.json has RA and asthma; atopic dermatitis (ICD-10 L20) added here until it does
        "diseases": {**{k: v["icd10_prefixes"] for k, v in vocab["diseases"].items() if isinstance(v, dict)},
                     **({} if "ad" in vocab["diseases"] else {"ad": ["L20"]})},
    }
    json.dump(lookup, open(os.path.join(ROOT, "src", "mock", "import_lookup.json"), "w", encoding="utf-8"), indent=1)
    print(f"{len(lookup_records)} records, {len(items)} review items, PDFs missing for: {no_pdf or 'none'}")


if __name__ == "__main__":
    main()
