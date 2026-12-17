"""Sort ONE rule record with Sakina's sorting script (MATCHER_DIR/scripts/sort_criteria.py), without touching her repo.

Her script only runs as a batch (every record in claude-generated/, files written to normalized/). The upload needs
one record sorted in memory, so sort_record() below is the body of the loop in her main(), calling HER functions
(Vocab, walk, ...) loaded from her file. If she changes that loop, check_against_repo() shows any difference:
    python -c "from app.services.sorting import check_against_repo; check_against_repo()"
"""
import importlib.util
import json
import os
import sys
from functools import lru_cache

from .. import config


@lru_cache(maxsize=1)
def _sc():
    """Sakina's scripts/sort_criteria.py, loaded as a module (read from her cloned repo)."""
    path = config.MATCHER_DIR / "scripts" / "sort_criteria.py"
    spec = importlib.util.spec_from_file_location("sort_criteria", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@lru_cache(maxsize=1)
def _vocab():
    return _sc().Vocab(str(config.MATCHER_DIR / "vocab" / "vocab.json"))


def _fixes() -> dict:
    p = config.MATCHER_DIR / "normalized" / "manual_fixes.json"
    return json.load(open(p, encoding="utf-8")) if p.is_file() else {}


TYPED_MARKER = "typed/v1"   # phase1/contract.py VERSION: records written under the typed contract carry this in record["contract"]


@lru_cache(maxsize=1)
def _typed():
    """Yusra's phase1/typed_sort.py (the sorter for records written under the typed contract), from her cloned repo."""
    if str(config.PHASE1_DIR) not in sys.path:
        sys.path.append(str(config.PHASE1_DIR))   # END of sys.path, so our own 'app' package wins (same as extraction.phase1())
    from phase1 import typed_sort
    return typed_sort


def sort_record(rec: dict, rid: str, source_file: str = "") -> tuple[dict, list[dict]]:
    """One rule record (dict) in -> (sorted record, rows) out.
    Records marked "contract": "typed/v1" go to Yusra's typed sorter; every other record goes to Sakina's sorter, unchanged (below)."""
    if rec.get("contract") == TYPED_MARKER:
        return _typed().sort_record_typed(rec, rid, source_file, _sc(), _vocab(), _fixes())
    return _sort_record_sakina(rec, rid, source_file)


def _sort_record_sakina(rec: dict, rid: str, source_file: str = "") -> tuple[dict, list[dict]]:
    """Same as one turn of the loop in Sakina's main()."""
    sc, V = _sc(), _vocab()
    svc = rec.get("service", {})
    requested = V.ingredient(svc.get("generic_name", "")) or V.ingredient(svc.get("drug_name", ""))
    rows, inds = [], []
    rec_fixes = {k: v for k, v in (_fixes().get(rid) or {}).items() if not k.startswith("_")}
    used = set()
    for ind in rec.get("indications", []):
        disease = V.disease_of(ind.get("indication_name"))
        has_mn = any(s.get("tier") == "medically_necessary" for s in ind.get("criteria_sets", []))
        sets = []
        for s in ind.get("criteria_sets", []):
            in_scope = disease in ("ra", "asthma") and (s.get("tier") == "medically_necessary" or not has_mn)
            ctx = {"indication": ind, "set": s, "disease": disease, "requested_drug": requested,
                   "in_scope": in_scope, "fixes": rec_fixes, "used_fixes": used}
            sets.append({"tier": s.get("tier"), "therapy_phase": s.get("therapy_phase"), "in_scope": in_scope,
                         "root": sc.walk(s["root"], ctx, V, rows, {})})
        inds.append({"indication_id": ind.get("indication_id"), "indication_name": ind.get("indication_name"),
                     "disease": disease, "icd10_codes": [(c.get("code") if isinstance(c, dict) else str(c)) for c in ind.get("icd10_codes") or []],
                     "criteria_sets": sets})
    out = {"format": "sorted_rule_record/v1", "record_id": rid,
           "record_id_inside_file": rec.get("record_id"),
           "source_file": source_file,
           "drug": svc.get("drug_name"), "requested_ingredient": requested,
           "payer": rec.get("payer", {}).get("payer_name"), "status": rec.get("status"),
           "indications": inds}
    return out, rows


def check_against_repo() -> bool:
    """Re-sort every record in Yusra's claude-generated/ and compare with Sakina's normalized/ files."""
    sc, ok = _sc(), True
    records = sc.load_records(str(config.PHASE1_DIR))
    for rid, path in sorted(records.items()):
        mine = config.MATCHER_DIR / "normalized" / f"{rid}.json"
        if not mine.is_file():
            print(f"  {rid:42} no file in normalized/ to compare with")
            continue
        src = os.path.relpath(path, config.PHASE1_DIR).replace("\\", "/")
        out, _ = sort_record(json.load(open(path, encoding="utf-8")), rid, src)
        theirs = json.load(open(mine, encoding="utf-8"))
        # source_file is only a label (Yusra moved some records into subfolders after Sakina sorted them)
        same = {**out, "source_file": None} == {**theirs, "source_file": None}
        ok &= same
        print(f"  {rid:42} {'same' if same else 'DIFFERENT'}")
    print("All records match Sakina's normalized/ files." if ok else "Some records differ: see above.")
    return ok
