# """Policy upload (step 8): PDF -> Yusra's Phase 1 (draft record) -> Sakina's sorter -> a new DRAFT version + review items.

# Runs in a background thread; the UI polls GET /runs/{id}. Only one upload at a time (Phase 1's spend counter is shared).
# Yusra's code is used as it is (read from her repo). The backend only:
#   - watches her AI calls (by their stage names) to show progress, and in replay mode answers them itself
#   - sorts the result with Sakina's sorter (services/sorting.py)
#   - turns what is still open into review items: Sakina's sorter flags, Yusra's leftover errors/warnings,
#     and every select_by fork (the sorter cannot read one yet, so its requirements would not be checked)
#   - saves it as a new version that is NOT used for patient checks until a KB reviewer approves it

# Modes (config.LLM_MODE): off | replay (free) | openai (credits). See config.py.
# """
# import copy
# import logging
# import sys
# import threading
# import traceback
# from functools import lru_cache
# from pathlib import Path

# from sqlalchemy import select

# from .. import audit, config
# from ..db import SessionLocal
# from ..models import ReviewItem, RuleRecord, Run, User
# from ..timeutil import now
# from . import records as rsvc
# from . import sorting

# log = logging.getLogger("pa.upload")

# # Maria's payer names -> (Yusra's payer profile, payer part of our record ids, plan part of our record ids)
# PAYER_NAMES = ["UnitedHealthcare", "Cigna", "Humana", "Blue Shield of California", "Blue Shield of California Medi-Cal"]
# PAYERS = {
#     "unitedhealthcare": ("uhc", "uhc", "commercial"),
#     "cigna": ("cigna", "cigna", "commercial"),
#     "humana": ("humana", "humana", "medicare"),
#     "blue shield of california": ("blue_shield", "blue_shield_ca", "commercial"),
#     "blue shield of california medi-cal": ("blue_shield", "bsca", "medicaid"),
# }

# RUN_LOCK = threading.Lock()          # one upload at a time
# _live: dict[str, dict] = {}          # run_id -> {"progress", "step"} while a run is going (read by GET /runs)


# class UploadRefused(Exception):
#     """Plain-language reason the upload can't start (becomes a 400/409)."""
#     def __init__(self, status: int, code: str, message: str):
#         super().__init__(message)
#         self.status, self.code, self.message = status, code, message


# # ------------------------------------------------------------------ Yusra's code
# @lru_cache(maxsize=1)
# def phase1():
#     """Yusra's phase1 package, from her cloned repo. Appended to the END of sys.path so our own 'app' package wins
#     (her repo also has an app.py)."""
#     if str(config.PHASE1_DIR) not in sys.path:
#         sys.path.append(str(config.PHASE1_DIR))
#     from phase1 import coordinator, examples, llm, reader  # noqa: E402
#     return coordinator, examples, llm, reader


# def payer_parts(payer: str) -> tuple[str, str, str]:
#     p = PAYERS.get((payer or "").strip().lower())
#     if not p:
#         raise UploadRefused(400, "BAD_PAYER", f"Unknown payer '{payer}'. Use one of: {', '.join(PAYER_NAMES)}.")
#     return p


# def base_id_for(drug: str, payer: str) -> str:
#     _, part, plan = payer_parts(payer)
#     _, _, _, reader = phase1()
#     return f"{reader.slugify(drug)}__{part}__{plan}"


# def model_prices() -> tuple[str, float, float]:
#     """(model, USD per 1M input tokens, USD per 1M output tokens) for OPENAI_MODEL. Raises UploadRefused if unknown."""
#     import os
#     model = os.environ.get("OPENAI_MODEL", "gpt-5-mini")
#     if config.OPENAI_PRICE_IN_PER_M and config.OPENAI_PRICE_OUT_PER_M:
#         return model, float(config.OPENAI_PRICE_IN_PER_M), float(config.OPENAI_PRICE_OUT_PER_M)
#     if model in config.MODEL_PRICES:
#         return (model, *config.MODEL_PRICES[model])
#     raise UploadRefused(409, "UNKNOWN_MODEL_PRICE",
#                         f"The backend doesn't know the price of '{model}', so it can't count the cost or enforce the cap. "
#                         "Add OPENAI_PRICE_IN_PER_M and OPENAI_PRICE_OUT_PER_M (USD per 1M tokens) to the backend's .env.")


# def check_can_start(payer: str, drug: str) -> str:
#     """Raises UploadRefused if this upload can't run now. Returns the base record id."""
#     mode = config.LLM_MODE
#     if mode not in ("replay", "openai"):
#         raise UploadRefused(409, "EXTRACTION_OFF",
#                             "Policy extraction is switched off on the backend (LLM_MODE=off), so no credits can be spent. "
#                             "Set LLM_MODE=replay (free) or LLM_MODE=openai in the backend's .env and restart it.")
#     if not drug.strip():
#         raise UploadRefused(400, "BAD_DRUG", "Type the drug name.")
#     base = base_id_for(drug, payer)
#     if mode == "openai":
#         import os
#         if not os.environ.get("OPENAI_API_KEY"):
#             raise UploadRefused(409, "NO_API_KEY", "LLM_MODE=openai but OPENAI_API_KEY is not set in the backend's .env.")
#         model_prices()
#     if mode == "replay" and base not in rsvc.original_index():
#         raise UploadRefused(409, "NO_REPLAY_RECORD",
#                             f"Replay mode only works for a drug + payer that already has a finished record ({base} has none). "
#                             "Use LLM_MODE=openai to extract a new one.")
#     return base


# # ------------------------------------------------------------------ progress + replay answers
# def _set(run_id: str, progress: int, step: str) -> None:
#     st = _live.setdefault(run_id, {})
#     st["progress"], st["step"] = max(progress, st.get("progress", 0)), step


# def _watch(run_id: str, llm):
#     """Wrap Yusra's llm.call_json to report progress from the stage name. Returns the original to put back."""
#     original = llm.call_json
#     counts = {"n": 0, "done": 0}
#     lock = threading.Lock()

#     def watched(system, user, stage, *a, **kw):
#         name = stage.split("[", 1)[-1].rstrip("]") if "[" in stage else ""
#         if stage.startswith("discover"):
#             _set(run_id, 8, "Finding the conditions the policy covers")
#         elif stage == "envelope":
#             _set(run_id, 12, "Reading the drug and policy details")
#         elif stage.startswith("extract"):
#             _set(run_id, 15 + int(55 * counts["done"] / max(counts["n"], 1)), f"Writing requirements: {name}")
#         elif stage.startswith("fix"):
#             _set(run_id, 72, f"Fixing errors the checks found: {name}")
#         elif stage.startswith("review"):
#             _set(run_id, 80, f"AI review: {name}")
#         out = original(system, user, stage, *a, **kw)
#         with lock:
#             if stage.startswith("discover"):
#                 counts["n"] = len(out.get("indications") or [])
#             elif stage.startswith("extract"):
#                 counts["done"] += 1
#                 _set(run_id, 15 + int(55 * counts["done"] / max(counts["n"], 1)),
#                      f"Requirements written for {counts['done']} of {counts['n']} condition(s); checking them against the PDF")
#         return out

#     llm.call_json = watched
#     return original


# def _replay_backend(finished: dict, examples):
#     """Answers each AI question from the finished record (no API call, cost 0). Same answer shapes as the real model."""
#     svc, routing = finished.get("service") or {}, finished.get("benefit_routing") or {}
#     by_name = {(i.get("indication_name") or "").strip().lower(): i for i in finished.get("indications", [])}

#     def extract_answer(ind: dict) -> dict:
#         return {"indication_name": ind.get("indication_name"), "coverage_status": ind.get("coverage_status", "addressed"),
#                 "icd10_codes": copy.deepcopy(ind.get("icd10_codes") or []),
#                 "prescriber_specialties_accepted": copy.deepcopy(ind.get("prescriber_specialties_accepted") or []),
#                 "criteria_sets": [{"tier": cs.get("tier"), "therapy_phase": cs.get("therapy_phase"),
#                                    "auth_duration_months": cs.get("auth_duration_months"),
#                                    "auth_duration_unit": cs.get("auth_duration_unit"),
#                                    "auth_duration_doses": cs.get("auth_duration_doses"),
#                                    "root": examples._convert_node(cs["root"])} for cs in ind.get("criteria_sets", [])]}

#     def answer(system, user, stage):
#         if stage.startswith("discover"):
#             return {"indications": [{"indication_name": i["indication_name"], "heading_quote": i["indication_name"]}
#                                     for i in finished.get("indications", [])]}, 0, 0
#         if stage == "envelope":
#             return {"drug_name": svc.get("drug_name"), "generic_name": svc.get("generic_name"),
#                     "manufacturer": svc.get("manufacturer"), "route": svc.get("route"),
#                     "benefit_type": routing.get("benefit_type"),
#                     "hcpcs_codes": [c.get("code") for c in svc.get("hcpcs_codes") or [] if c.get("code")],
#                     "routing_notes": routing.get("routing_notes"), "products_affected": svc.get("products_affected")}, 0, 0
#         if stage.startswith("extract"):
#             name = stage.split("[", 1)[-1].rstrip("]").strip().lower()
#             ind = by_name.get(name)
#             if ind is None:
#                 raise ValueError(f"replay: the finished record has no condition called '{name}'")
#             return extract_answer(ind), 0, 0
#         raise ValueError(f"replay mode has no answer for the AI step '{stage}'")
#     return answer


# # ------------------------------------------------------------------ turning the result into review items
# def _leaf_item(record_id, sorted_rec, ind, cs, leaf, pdf_url, reasons):
#     return {"item_id": rsvc.item_id_for(record_id, leaf["key"]), "record_id": record_id, "drug": sorted_rec.get("drug"),
#             "payer": sorted_rec.get("payer"), "key": leaf["key"], "criterion_id": leaf["criterion_id"], "text": leaf["text"],
#             "check": leaf["check"], "params": leaf.get("params"), "notes": leaf.get("notes", []), "reasons": list(reasons),
#             "in_scope": bool(leaf.get("in_scope", cs.get("in_scope"))), "indication_name": ind["indication_name"],
#             "tier": cs["tier"], "phase": cs["therapy_phase"],
#             "source": {"section": ind["indication_name"], "page": None, "policy": None}, "pdf_url": pdf_url}


# def _other_item(record_id, sorted_rec, ind, key, text, reasons, pdf_url, notes=()):
#     cs0 = (ind.get("criteria_sets") or [{}])[0]
#     return {"item_id": rsvc.item_id_for(record_id, key), "record_id": record_id, "drug": sorted_rec.get("drug"),
#             "payer": sorted_rec.get("payer"), "key": key, "criterion_id": None, "text": text, "check": "other",
#             "params": None, "notes": list(notes), "reasons": list(reasons),
#             "in_scope": any(cs.get("in_scope") for cs in ind.get("criteria_sets") or []),
#             "indication_name": ind.get("indication_name"), "tier": cs0.get("tier"), "phase": cs0.get("therapy_phase"),
#             "source": {"section": ind.get("indication_name"), "page": None, "policy": None}, "pdf_url": pdf_url}


# def _select_by_nodes(node, out):
#     if not isinstance(node, dict):
#         return out
#     if node.get("node_type") == "select_by":
#         out.append(node)
#     for c in node.get("children") or []:
#         _select_by_nodes(c, out)
#     for b in (node.get("branches") or {}).values():
#         _select_by_nodes(b, out)
#     return out


# def review_items_for(record_id: str, sorted_rec: dict, original: dict, findings: dict, items: list, pdf_url) -> list:
#     """items from records.build (sorter flags) + Yusra's leftover findings + select_by warnings -> [(key, item_json)]."""
#     by_key = {k: it for k, it in items}
#     leaf_at = {}
#     sorted_inds = {i["indication_id"]: i for i in sorted_rec["indications"]}
#     for ind in sorted_rec["indications"]:
#         for cs in ind["criteria_sets"]:
#             for lf in rsvc.leaves(cs["root"]):
#                 leaf_at.setdefault((ind["indication_id"], lf.get("criterion_id")), (lf, ind, cs))
#     for iid, fs in findings.items():
#         ind = sorted_inds.get(iid, {"indication_id": iid, "indication_name": iid, "criteria_sets": []})
#         for n, f in enumerate(x for x in fs if x.severity in ("error", "warning")):
#             reason = f"Phase 1 check ({f.severity}, {f.kind}): {f.message}" + (f" Suggestion: {f.suggestion}" if f.suggestion else "")
#             hit = leaf_at.get((iid, f.criterion_id)) if f.criterion_id else None
#             if hit:
#                 lf, ind_, cs = hit
#                 if lf["key"] in by_key:
#                     by_key[lf["key"]]["reasons"].append(reason)
#                 else:
#                     by_key[lf["key"]] = _leaf_item(record_id, sorted_rec, ind_, cs, lf, pdf_url, [reason])
#             else:
#                 key = f"{iid}::phase1::{f.kind}::{n}"
#                 by_key[key] = _other_item(record_id, sorted_rec, ind, key, f.message, [reason], pdf_url,
#                                           [f.suggestion] if f.suggestion else [])
#     for ind in original.get("indications", []):
#         iid = ind.get("indication_id")
#         nodes = [n for cs in ind.get("criteria_sets", []) for n in _select_by_nodes(cs.get("root") or {}, [])]
#         for n, node in enumerate(nodes):
#             key = f"{iid}::select_by::{n}"
#             text = (f"Fork by {node.get('selector_key')} ({' / '.join(node.get('branches') or {})}): one branch applies "
#                     "depending on the request. The sorter cannot read this kind of group yet, so the requirements under it "
#                     "are NOT checked by the matcher. Do not approve until Sakina's sorter handles select_by.")
#             by_key[key] = _other_item(record_id, sorted_rec, sorted_inds.get(iid, {"indication_name": ind.get("indication_name"),
#                                                                                  "criteria_sets": []}),
#                                       key, text, ["select_by is not supported by the sorter yet"], pdf_url)
#     return list(by_key.items())


# # ------------------------------------------------------------------ the run
# def _finish(run_id: str, **fields) -> None:
#     with SessionLocal() as db:
#         run = db.get(Run, run_id)
#         for k, v in fields.items():
#             setattr(run, k, v)
#         db.commit()


# def start(run_id: str) -> None:
#     """Called after POST /policies saved the Run row and took RUN_LOCK. Releases the lock when done."""
#     _live[run_id] = {"progress": 2, "step": "Starting"}
#     threading.Thread(target=_run, args=(run_id,), name=f"upload-{run_id}", daemon=True).start()


# def _run(run_id: str) -> None:
#     llm = None
#     lines: list[str] = []
#     original_call, mode = None, config.LLM_MODE
#     try:
#         coordinator, examples, llm, reader = phase1()
#         with SessionLocal() as db:
#             run = db.get(Run, run_id)
#             run.status, run.mode = "running", mode
#             db.commit()
#             pdf, payer, drug, username = run.pdf_path, run.payer, run.drug, run.started_by
#         payer_id, _, plan = payer_parts(payer)
#         base = base_id_for(drug, payer)

#         llm.reset()
#         if mode == "replay":
#             finished_path = rsvc.original_index()[base]
#             import json
#             llm.set_backend(_replay_backend(json.loads(Path(finished_path).read_text(encoding="utf-8")), examples))
#             rounds, ai_review = 0, False      # nothing to fix or review with a replayed answer
#             lines.append(f"replay mode: AI answers taken from {Path(finished_path).name}")
#         else:
#             llm.set_backend(None)
#             model, p_in, p_out = model_prices()
#             llm.MODEL, llm.PRICE_IN_PER_M, llm.PRICE_OUT_PER_M = model, p_in, p_out   # correct prices -> correct cost and cap
#             rounds, ai_review = config.FIX_ROUNDS, config.AI_REVIEW
#             lines.append(f"openai mode: model {model} (${p_in}/${p_out} per 1M tokens in/out), cap ${llm.cap():.2f}, "
#                          f"fix rounds {rounds}, AI review {ai_review}")
#         original_call = _watch(run_id, llm)

#         _set(run_id, 4, "Reading the PDF")
#         d = coordinator.draft(pdf, payer_id, drug, rounds=rounds, workers=4, ai_review=ai_review)
#         lines += d.log
#         if not d.record.get("indications"):
#             raise RuntimeError("No conditions were found in this PDF. Check that the payer is right; the run log has details.")
#         lob = ((d.record.get("policy_source") or {}).get("line_of_business") or "").lower()
#         if lob and lob not in ("unknown", plan):
#             lines.append(f"NOTE: the PDF's line of business is '{lob}' but the upload picked {payer} ({plan}).")

#         _set(run_id, 86, "Sorting the requirements (Sakina's sorter)")
#         with SessionLocal() as db:
#             existing = list(db.scalars(select(RuleRecord).where(RuleRecord.base_id == base)))
#             version = (max(r.version or 1 for r in existing) + 1) if existing else 1
#             record_id = base if version == 1 else f"{base}__v{version}"
#             sorted_rec, _rows = sorting.sort_record(copy.deepcopy(d.record), record_id, Path(pdf).name)
#             sorted_rec["payer"] = payer                       # Maria's payer name, as in the other records
#             sorted_rec["status"] = "draft"

#             _set(run_id, 93, "Saving the draft and its review items")
#             detail, items = rsvc.build(record_id, sorted_rec, d.record, Path(pdf))
#             items = review_items_for(record_id, sorted_rec, d.record, d.findings, items, detail["pdf_url"])
#             db.add(RuleRecord(record_id=record_id, drug=sorted_rec.get("drug") or drug,
#                               requested_ingredient=sorted_rec.get("requested_ingredient"), payer=payer,
#                               plan_type=rsvc.plan_type_of(record_id), status="draft", original_json=d.record,
#                               sorted_json=sorted_rec, sorted_sha256=rsvc.sha256_bytes(sorted_rec), detail_json=detail,
#                               pdf_path=pdf, base_id=base, version=version, in_use=False, source="upload", run_id=run_id))
#             db.flush()
#             for key, item_json in items:
#                 db.add(ReviewItem(item_id=item_json["item_id"], record_id=record_id, criterion_key=key, item_json=item_json))
#             cost = round(llm.spent(), 4)
#             user = db.scalar(select(User).where(User.username == username))
#             audit.write(db, user, "policy.extracted", f"{record_id} from {Path(pdf).name} ({mode}, ${cost:.4f}, {len(items)} review item(s))")
#             db.commit()
#         capped = sum("SpendCapExceeded" in line for line in d.log)
#         step = (f"Draft saved as {record_id} (version {version}) · {len(items)} item(s) to review · ${cost:.3f} spent"
#                 + (" · not used for patient checks until approved" if existing else "")
#                 + (f" · WARNING: the spending cap was reached, {capped} condition(s) are EMPTY (see review items)" if capped else ""))
#         _finish(run_id, status="done", progress=100, step=step, record_id=record_id, cost_usd=cost, log="\n".join(lines))
#         log.info("upload %s: %s", run_id, step)
#     except Exception as e:
#         cost = round(llm.spent(), 4) if llm else None
#         cap_hit = llm is not None and type(e).__name__ == "SpendCapExceeded"
#         if cap_hit:
#             msg = f"Stopped: the spending cap (${llm.cap():.2f}) was reached. Nothing was saved. Raise MAX_SPEND_USD to try again."
#         elif type(e).__name__ in ("FileDataError", "EmptyFileError"):
#             msg = "The PDF could not be opened (it may be damaged or password-protected)."
#         elif type(e).__name__ in ("AuthenticationError", "PermissionDeniedError"):
#             msg = "OpenAI refused the API key. Check OPENAI_API_KEY in the backend's .env."
#         elif type(e).__name__ in ("APIConnectionError", "APITimeoutError"):
#             msg = "Could not reach OpenAI (network). Check the internet connection and try again."
#         else:
#             msg = f"{type(e).__name__}: {e}"
#         lines.append(traceback.format_exc())
#         log.error("upload %s failed: %s", run_id, msg)
#         try:
#             _finish(run_id, status="failed", step="Stopped", error=msg, cost_usd=cost, log="\n".join(lines))
#             with SessionLocal() as db:
#                 run = db.get(Run, run_id)
#                 user = db.scalar(select(User).where(User.username == run.started_by))
#                 audit.write(db, user, "policy.extraction_failed", f"{run.filename} (${cost or 0:.4f}): {msg[:200]}")
#                 db.commit()
#         except Exception:
#             log.exception("upload %s: could not save the failure", run_id)
#     finally:
#         if original_call is not None:
#             llm.call_json = original_call
#         if llm is not None:
#             llm.set_backend(None)
#         _live.pop(run_id, None)
#         RUN_LOCK.release()


# def run_out(run: Run) -> dict:
#     live = _live.get(run.run_id) if run.status in ("queued", "running") else None
#     return {"run_id": run.run_id, "status": run.status,
#             "progress": live["progress"] if live else run.progress, "step": live["step"] if live else run.step,
#             "record_id": run.record_id, "error": run.error, "mode": run.mode, "cost_usd": run.cost_usd}


# def fail_stale_runs(db) -> int:
#     """On start: a run still 'running' was cut off by a restart."""
#     n = 0
#     for run in db.scalars(select(Run).where(Run.status.in_(("queued", "running")))):
#         run.status, run.step, run.error = "failed", "Stopped", "The backend was restarted during this run. Upload again."
#         n += 1
#     db.commit()
#     return n





"""Policy upload (step 8): PDF -> Yusra's Phase 1 (draft record) -> Sakina's sorter -> a new DRAFT version + review items.

Runs in a background thread; the UI polls GET /runs/{id}. Only one upload at a time (Phase 1's spend counter is shared).
Yusra's code is used as it is (read from her repo). The backend only:
  - watches her AI calls (by their stage names) to show progress, and in replay mode answers them itself
  - sorts the result with Sakina's sorter (services/sorting.py)
  - turns what is still open into review items: Sakina's sorter flags, Yusra's leftover errors/warnings,
    and every select_by fork (the sorter cannot read one yet, so its requirements would not be checked)
  - saves it as a new version that is NOT used for patient checks until a KB reviewer approves it

Modes (config.LLM_MODE): off | replay (free) | openai (credits). See config.py.
"""
import copy
import logging
import re
import sys
import threading
import traceback
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select

from .. import audit, config
from ..db import SessionLocal
from ..models import ReviewItem, RuleRecord, Run, User
from ..timeutil import now
from . import records as rsvc
from . import sorting

log = logging.getLogger("pa.upload")

# Maria's payer names -> (Yusra's payer profile, payer part of our record ids, plan part of our record ids)
PAYER_NAMES = ["UnitedHealthcare", "Cigna", "Humana", "Blue Shield of California", "Blue Shield of California Medi-Cal"]
PAYERS = {
    "unitedhealthcare": ("uhc", "uhc", "commercial"),
    "cigna": ("cigna", "cigna", "commercial"),
    "humana": ("humana", "humana", "medicare"),
    "blue shield of california": ("blue_shield", "blue_shield_ca", "commercial"),
    "blue shield of california medi-cal": ("blue_shield", "bsca", "medicaid"),
}

RUN_LOCK = threading.Lock()          # one upload at a time
_live: dict[str, dict] = {}          # run_id -> {"progress", "step"} while a run is going (read by GET /runs)


class UploadRefused(Exception):
    """Plain-language reason the upload can't start (becomes a 400/409)."""
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ------------------------------------------------------------------ Yusra's code
@lru_cache(maxsize=1)
def phase1():
    """Yusra's phase1 package, from her cloned repo. Appended to the END of sys.path so our own 'app' package wins
    (her repo also has an app.py)."""
    if str(config.PHASE1_DIR) not in sys.path:
        sys.path.append(str(config.PHASE1_DIR))
    from phase1 import coordinator, examples, llm, reader  # noqa: E402
    return coordinator, examples, llm, reader


def payer_parts(payer: str) -> tuple[str, str, str]:
    p = PAYERS.get((payer or "").strip().lower())
    if not p:
        raise UploadRefused(400, "BAD_PAYER", f"Unknown payer '{payer}'. Use one of: {', '.join(PAYER_NAMES)}.")
    return p


def base_id_for(drug: str, payer: str) -> str:
    _, part, plan = payer_parts(payer)
    _, _, _, reader = phase1()
    return f"{reader.slugify(drug)}__{part}__{plan}"


def model_prices() -> tuple[str, float, float]:
    """(model, USD per 1M input tokens, USD per 1M output tokens) for OPENAI_MODEL. Raises UploadRefused if unknown."""
    import os
    model = os.environ.get("OPENAI_MODEL", "gpt-5-mini")
    if config.OPENAI_PRICE_IN_PER_M and config.OPENAI_PRICE_OUT_PER_M:
        return model, float(config.OPENAI_PRICE_IN_PER_M), float(config.OPENAI_PRICE_OUT_PER_M)
    if model in config.MODEL_PRICES:
        return (model, *config.MODEL_PRICES[model])
    raise UploadRefused(409, "UNKNOWN_MODEL_PRICE",
                        f"The backend doesn't know the price of '{model}', so it can't count the cost or enforce the cap. "
                        "Add OPENAI_PRICE_IN_PER_M and OPENAI_PRICE_OUT_PER_M (USD per 1M tokens) to the backend's .env.")


def check_can_start(payer: str, drug: str) -> str:
    """Raises UploadRefused if this upload can't run now. Returns the base record id."""
    mode = config.LLM_MODE
    if mode not in ("replay", "openai"):
        raise UploadRefused(409, "EXTRACTION_OFF",
                            "Policy extraction is switched off on the backend (LLM_MODE=off), so no credits can be spent. "
                            "Set LLM_MODE=replay (free) or LLM_MODE=openai in the backend's .env and restart it.")
    if not drug.strip():
        raise UploadRefused(400, "BAD_DRUG", "Type the drug name.")
    base = base_id_for(drug, payer)
    if mode == "openai":
        import os
        if not os.environ.get("OPENAI_API_KEY"):
            raise UploadRefused(409, "NO_API_KEY", "LLM_MODE=openai but OPENAI_API_KEY is not set in the backend's .env.")
        model_prices()
    if mode == "replay" and base not in rsvc.original_index():
        raise UploadRefused(409, "NO_REPLAY_RECORD",
                            f"Replay mode only works for a drug + payer that already has a finished record ({base} has none). "
                            "Use LLM_MODE=openai to extract a new one.")
    return base


# ------------------------------------------------------------------ progress + replay answers
def _set(run_id: str, progress: int, step: str) -> None:
    st = _live.setdefault(run_id, {})
    st["progress"], st["step"] = max(progress, st.get("progress", 0)), step


def _watch(run_id: str, llm):
    """Wrap Yusra's llm.call_json to report progress from the stage name. Returns the original to put back."""
    original = llm.call_json
    counts = {"n": 0, "done": 0}
    lock = threading.Lock()

    def watched(system, user, stage, *a, **kw):
        name = stage.split("[", 1)[-1].rstrip("]") if "[" in stage else ""
        if stage.startswith("discover"):
            _set(run_id, 8, "Finding the conditions the policy covers")
        elif stage == "envelope":
            _set(run_id, 12, "Reading the drug and policy details")
        elif stage.startswith("extract"):
            _set(run_id, 15 + int(55 * counts["done"] / max(counts["n"], 1)), f"Writing requirements: {name}")
        elif stage.startswith("fix"):
            _set(run_id, 72, f"Fixing errors the checks found: {name}")
        elif stage.startswith("review"):
            _set(run_id, 80, f"AI review: {name}")
        out = original(system, user, stage, *a, **kw)
        with lock:
            if stage.startswith("discover"):
                counts["n"] = len(out.get("indications") or [])
            elif stage.startswith("extract"):
                counts["done"] += 1
                _set(run_id, 15 + int(55 * counts["done"] / max(counts["n"], 1)),
                     f"Requirements written for {counts['done']} of {counts['n']} condition(s); checking them against the PDF")
        return out

    llm.call_json = watched
    return original


def _replay_backend(finished: dict, examples):
    """Answers each AI question from the finished record (no API call, cost 0). Same answer shapes as the real model."""
    svc, routing = finished.get("service") or {}, finished.get("benefit_routing") or {}
    by_name = {(i.get("indication_name") or "").strip().lower(): i for i in finished.get("indications", [])}

    def extract_answer(ind: dict) -> dict:
        return {"indication_name": ind.get("indication_name"), "coverage_status": ind.get("coverage_status", "addressed"),
                "icd10_codes": copy.deepcopy(ind.get("icd10_codes") or []),
                "prescriber_specialties_accepted": copy.deepcopy(ind.get("prescriber_specialties_accepted") or []),
                "criteria_sets": [{"tier": cs.get("tier"), "therapy_phase": cs.get("therapy_phase"),
                                   "auth_duration_months": cs.get("auth_duration_months"),
                                   "auth_duration_unit": cs.get("auth_duration_unit"),
                                   "auth_duration_doses": cs.get("auth_duration_doses"),
                                   "root": examples._convert_node(cs["root"])} for cs in ind.get("criteria_sets", [])]}

    def answer(system, user, stage):
        if stage.startswith("discover"):
            return {"indications": [{"indication_name": i["indication_name"], "heading_quote": i["indication_name"]}
                                    for i in finished.get("indications", [])]}, 0, 0
        if stage == "envelope":
            return {"drug_name": svc.get("drug_name"), "generic_name": svc.get("generic_name"),
                    "manufacturer": svc.get("manufacturer"), "route": svc.get("route"),
                    "benefit_type": routing.get("benefit_type"),
                    "hcpcs_codes": [c.get("code") for c in svc.get("hcpcs_codes") or [] if c.get("code")],
                    "routing_notes": routing.get("routing_notes"), "products_affected": svc.get("products_affected")}, 0, 0
        if stage.startswith("extract"):
            name = stage.split("[", 1)[-1].rstrip("]").strip().lower()
            ind = by_name.get(name)
            if ind is None:
                raise ValueError(f"replay: the finished record has no condition called '{name}'")
            return extract_answer(ind), 0, 0
        raise ValueError(f"replay mode has no answer for the AI step '{stage}'")
    return answer


# ------------------------------------------------------------------ turning the result into review items
def _leaf_item(record_id, sorted_rec, ind, cs, leaf, pdf_url, reasons):
    return {"item_id": rsvc.item_id_for(record_id, leaf["key"]), "record_id": record_id, "drug": sorted_rec.get("drug"),
            "payer": sorted_rec.get("payer"), "key": leaf["key"], "criterion_id": leaf["criterion_id"], "text": leaf["text"],
            "check": leaf["check"], "params": leaf.get("params"), "notes": leaf.get("notes", []), "reasons": list(reasons),
            "in_scope": bool(leaf.get("in_scope", cs.get("in_scope"))), "indication_name": ind["indication_name"],
            "tier": cs["tier"], "phase": cs["therapy_phase"],
            "source": {"section": ind["indication_name"], "page": None, "policy": None}, "pdf_url": pdf_url}


def _other_item(record_id, sorted_rec, ind, key, text, reasons, pdf_url, notes=()):
    cs0 = (ind.get("criteria_sets") or [{}])[0]
    return {"item_id": rsvc.item_id_for(record_id, key), "record_id": record_id, "drug": sorted_rec.get("drug"),
            "payer": sorted_rec.get("payer"), "key": key, "criterion_id": None, "text": text, "check": "other",
            "params": None, "notes": list(notes), "reasons": list(reasons),
            "in_scope": any(cs.get("in_scope") for cs in ind.get("criteria_sets") or []),
            "indication_name": ind.get("indication_name"), "tier": cs0.get("tier"), "phase": cs0.get("therapy_phase"),
            "source": {"section": ind.get("indication_name"), "page": None, "policy": None}, "pdf_url": pdf_url}


def _select_by_nodes(node, out):
    if not isinstance(node, dict):
        return out
    if node.get("node_type") == "select_by":
        out.append(node)
    for c in node.get("children") or []:
        _select_by_nodes(c, out)
    for b in (node.get("branches") or {}).values():
        _select_by_nodes(b, out)
    return out



def _has_empty_group(sorted_ind: dict) -> bool:
    """True if any group in this condition's sorted sets has no children: that is what an unreadable fork leaves behind."""
    def empty(n):
        if not isinstance(n, dict) or n.get("node_type") == "criterion":
            return False
        kids = n.get("children")
        return not kids or any(empty(c) for c in kids)
    return any(empty(cs.get("root")) for cs in sorted_ind.get("criteria_sets", []))


def review_items_for(record_id: str, sorted_rec: dict, original: dict, findings: dict, items: list, pdf_url) -> list:
    """items from records.build (sorter flags) + Yusra's leftover findings + select_by warnings -> [(key, item_json)]."""
    by_key = {k: it for k, it in items}
    leaf_at = {}
    sorted_inds = {i["indication_id"]: i for i in sorted_rec["indications"]}
    for ind in sorted_rec["indications"]:
        for cs in ind["criteria_sets"]:
            for lf in rsvc.leaves(cs["root"]):
                leaf_at.setdefault((ind["indication_id"], lf.get("criterion_id")), (lf, ind, cs))
    for iid, fs in findings.items():
        ind = sorted_inds.get(iid, {"indication_id": iid, "indication_name": iid, "criteria_sets": []})
        for n, f in enumerate(x for x in fs if x.severity in ("error", "warning")):
            reason = f"Phase 1 check ({f.severity}, {f.kind}): {f.message}" + (f" Suggestion: {f.suggestion}" if f.suggestion else "")
            hit = leaf_at.get((iid, f.criterion_id)) if f.criterion_id else None
            if hit:
                lf, ind_, cs = hit
                if lf["key"] in by_key:
                    by_key[lf["key"]]["reasons"].append(reason)
                else:
                    by_key[lf["key"]] = _leaf_item(record_id, sorted_rec, ind_, cs, lf, pdf_url, [reason])
            else:
                key = f"{iid}::phase1::{f.kind}::{n}"
                by_key[key] = _other_item(record_id, sorted_rec, ind, key, f.message, [reason], pdf_url,
                                          [f.suggestion] if f.suggestion else [])
    for ind in original.get("indications", []):
        iid = ind.get("indication_id")
        nodes = [n for cs in ind.get("criteria_sets", []) for n in _select_by_nodes(cs.get("root") or {}, [])]
        if not _has_empty_group(sorted_inds.get(iid) or {}):    # the sorter turned the fork into a real group: nothing is left unchecked
            nodes = []
        for n, node in enumerate(nodes):
            key = f"{iid}::select_by::{n}"
            text = (f"Fork by {node.get('selector_key')} ({' / '.join(node.get('branches') or {})}): one branch applies "
                    "depending on the request. The sorter cannot read this kind of group yet, so the requirements under it "
                    "are NOT checked by the matcher. Do not approve until Sakina's sorter handles select_by.")
            by_key[key] = _other_item(record_id, sorted_rec, sorted_inds.get(iid, {"indication_name": ind.get("indication_name"),
                                                                                 "criteria_sets": []}),
                                      key, text, ["select_by is not supported by the sorter yet"], pdf_url)
    return list(by_key.items())


# ------------------------------------------------------------------ drug-wide restriction -> every condition
COMBINATION = re.compile(r"in combination with|concurrent use", re.I)


def _has_combination(node) -> bool:
    if not isinstance(node, dict):
        return False
    if node.get("node_type") == "criterion":
        return node.get("criterion_type") == "combination_exclusion"
    return any(_has_combination(c) for c in node.get("children") or []) or \
        any(_has_combination(b) for b in (node.get("branches") or {}).values())


def copy_combination_exclusion(record: dict) -> int:
    """Some policies (Cigna) state "not in combination with another biologic" ONCE, under 'Conditions Not Covered'. Phase 1
    puts that in the record-level exclusions, which the matcher never reads, so no condition would check it. As in the
    Claude-generated records and Yusra's corrected samples, copy it (the PDF's own words) into every criteria set that does
    not already have it. Returns how many sets got it. Pure code, no model call."""
    found = [e for e in record.get("exclusions") or []
             if COMBINATION.search(f"{e.get('indication_name', '')} {e.get('notes', '')}")]
    if not found:
        return 0
    e = found[0]
    text = (e.get("notes") or e.get("indication_name") or "").strip()
    n = 0
    for ind in record.get("indications", []):
        for cs in ind.get("criteria_sets", []):
            root = cs.get("root") or {}
            if _has_combination(root):
                continue
            crit = {"node_type": "criterion",
                    "criterion_id": f"{cs.get('therapy_phase') or 'set'}_combination_exclusion",
                    "criterion_type": "combination_exclusion", "description": text, "criticality": "critical",
                    "parameters": {}, "source": e.get("source") or {},
                    "copied_from": f"record exclusions: {e.get('indication_name')}"}
            if root.get("node_type") == "group" and root.get("operator") == "ALL":
                root.setdefault("children", []).append(crit)
            else:
                cs["root"] = {"node_type": "group", "operator": "ALL", "label": root.get("label"), "children": [root, crit]}
            n += 1
    return n


# ------------------------------------------------------------------ the run
def _finish(run_id: str, **fields) -> None:
    with SessionLocal() as db:
        run = db.get(Run, run_id)
        for k, v in fields.items():
            setattr(run, k, v)
        db.commit()


def start(run_id: str) -> None:
    """Called after POST /policies saved the Run row and took RUN_LOCK. Releases the lock when done."""
    _live[run_id] = {"progress": 2, "step": "Starting"}
    threading.Thread(target=_run, args=(run_id,), name=f"upload-{run_id}", daemon=True).start()


def _run(run_id: str) -> None:
    llm = None
    lines: list[str] = []
    original_call, mode = None, config.LLM_MODE
    try:
        coordinator, examples, llm, reader = phase1()
        with SessionLocal() as db:
            run = db.get(Run, run_id)
            run.status, run.mode = "running", mode
            db.commit()
            pdf, payer, drug, username = run.pdf_path, run.payer, run.drug, run.started_by
        payer_id, _, plan = payer_parts(payer)
        base = base_id_for(drug, payer)

        llm.reset()
        if mode == "replay":
            finished_path = rsvc.original_index()[base]
            import json
            llm.set_backend(_replay_backend(json.loads(Path(finished_path).read_text(encoding="utf-8")), examples))
            rounds, ai_review = 0, False      # nothing to fix or review with a replayed answer
            lines.append(f"replay mode: AI answers taken from {Path(finished_path).name}")
        else:
            llm.set_backend(None)
            model, p_in, p_out = model_prices()
            llm.MODEL, llm.PRICE_IN_PER_M, llm.PRICE_OUT_PER_M = model, p_in, p_out   # correct prices -> correct cost and cap
            rounds, ai_review = config.FIX_ROUNDS, config.AI_REVIEW
            lines.append(f"openai mode: model {model} (${p_in}/${p_out} per 1M tokens in/out), cap ${llm.cap():.2f}, "
                         f"fix rounds {rounds}, AI review {ai_review}")
        original_call = _watch(run_id, llm)

        _set(run_id, 4, "Reading the PDF")
        d = coordinator.draft(pdf, payer_id, drug, rounds=rounds, workers=4, ai_review=ai_review)
        lines += d.log
        if not d.record.get("indications"):
            raise RuntimeError("No conditions were found in this PDF. Check that the payer is right; the run log has details.")
        lob = ((d.record.get("policy_source") or {}).get("line_of_business") or "").lower()
        if lob and lob not in ("unknown", plan):
            lines.append(f"NOTE: the PDF's line of business is '{lob}' but the upload picked {payer} ({plan}).")

        copied = copy_combination_exclusion(d.record)
        if copied:
            lines.append(f"copied the drug-wide 'in combination with' restriction into {copied} criteria set(s)")

        _set(run_id, 86, "Sorting the requirements (Sakina's sorter)")
        sorted_rec, _rows = sorting.sort_record(copy.deepcopy(d.record), base, Path(pdf).name)
        with SessionLocal() as db:
            # link to an existing record by the ACTIVE INGREDIENT the AI read from the PDF (+ payer + plan), not by the
            # typed name, so "Cimizia" still becomes a new version of cimzia__cigna__commercial. In-use records first.
            ing, (_, part, _plan) = sorted_rec.get("requested_ingredient"), payer_parts(payer)
            if ing:
                same = sorted(db.scalars(select(RuleRecord).where(RuleRecord.requested_ingredient == ing)),
                              key=lambda r: (not r.in_use, r.source != "repo"))
                hit = next((r for r in same if (r.base_id or r.record_id).split("__")[1:3] == [part, plan]), None)
                if hit and (hit.base_id or hit.record_id) != base:
                    lines.append(f"linked to {hit.base_id or hit.record_id} by ingredient {ing} (typed drug name gave {base})")
                    base = hit.base_id or hit.record_id
            existing = list(db.scalars(select(RuleRecord).where(RuleRecord.base_id == base)))
            version = (max(r.version or 1 for r in existing) + 1) if existing else 1
            record_id = base if version == 1 else f"{base}__v{version}"
            sorted_rec["record_id"] = record_id
            sorted_rec["payer"] = payer                       # Maria's payer name, as in the other records
            sorted_rec["status"] = "draft"

            _set(run_id, 93, "Saving the draft and its review items")
            detail, items = rsvc.build(record_id, sorted_rec, d.record, Path(pdf))
            items = review_items_for(record_id, sorted_rec, d.record, d.findings, items, detail["pdf_url"])
            if copied:
                first = sorted_rec["indications"][0]
                key = "record::combination_exclusion_copied"
                items.append((key, _other_item(record_id, sorted_rec, {**first, "indication_name": "All conditions"}, key,
                    f"The policy's drug-wide restriction (not in combination with another biologic / targeted synthetic drug) "
                    f"is listed once under 'Conditions Not Covered'. The backend copied it into {copied} criteria set(s) so the "
                    "matcher checks it. Confirm it belongs in every condition.",
                    ["copied from the record's exclusions (Phase 1 does not put it in each condition)"], detail["pdf_url"])))
            for n, name in enumerate(re.findall(r"could not find the heading of '(.+?)' in the PDF text", "\n".join(d.log))):
                key = f"record::condition_skipped::{n}"     # a condition the policy lists that Phase 1 never read: nothing of it is in the record
                item = _other_item(record_id, sorted_rec, {"indication_name": name, "criteria_sets": []}, key,
                                   f"The policy lists '{name}', but its heading was not found in the PDF text, so none of its requirements are in this record.",
                                   [f"Phase 1 check (error, condition_skipped): '{name}' is listed in the policy but was skipped"], detail["pdf_url"])
                # scope comes from the same rule the sorter uses on a condition's name (RA or asthma = in scope)
                item["in_scope"] = sorting._vocab().disease_of(name) in ("ra", "asthma")
                items.append((key, item))
            db.add(RuleRecord(record_id=record_id, drug=sorted_rec.get("drug") or drug,
                              requested_ingredient=sorted_rec.get("requested_ingredient"), payer=payer,
                              plan_type=rsvc.plan_type_of(record_id), status="draft", original_json=d.record,
                              sorted_json=sorted_rec, sorted_sha256=rsvc.sha256_bytes(sorted_rec), detail_json=detail,
                              pdf_path=pdf, base_id=base, version=version, in_use=False, source="upload", run_id=run_id))
            db.flush()
            for key, item_json in items:
                db.add(ReviewItem(item_id=item_json["item_id"], record_id=record_id, criterion_key=key, item_json=item_json))
            cost = round(llm.spent(), 4)
            user = db.scalar(select(User).where(User.username == username))
            audit.write(db, user, "policy.extracted", f"{record_id} from {Path(pdf).name} ({mode}, ${cost:.4f}, {len(items)} review item(s))")
            db.commit()
        capped = sum("SpendCapExceeded" in line for line in d.log)
        shown = sum(1 for _, it in items if not rsvc.is_hidden(it))   # the same items the review queue shows
        step = (f"Draft saved as {record_id} (version {version}) · {shown} item(s) to review · ${cost:.3f} spent"
                + (" · not used for patient checks until approved" if existing else "")
                + (f" · WARNING: the spending cap was reached, {capped} condition(s) are EMPTY (see review items)" if capped else ""))
        _finish(run_id, status="done", progress=100, step=step, record_id=record_id, cost_usd=cost, log="\n".join(lines))
        log.info("upload %s: %s", run_id, step)
    except Exception as e:
        cost = round(llm.spent(), 4) if llm else None
        cap_hit = llm is not None and type(e).__name__ == "SpendCapExceeded"
        if cap_hit:
            msg = f"Stopped: the spending cap (${llm.cap():.2f}) was reached. Nothing was saved. Raise MAX_SPEND_USD to try again."
        elif type(e).__name__ in ("FileDataError", "EmptyFileError"):
            msg = "The PDF could not be opened (it may be damaged or password-protected)."
        elif type(e).__name__ in ("AuthenticationError", "PermissionDeniedError"):
            msg = "OpenAI refused the API key. Check OPENAI_API_KEY in the backend's .env."
        elif type(e).__name__ in ("APIConnectionError", "APITimeoutError"):
            msg = "Could not reach OpenAI (network). Check the internet connection and try again."
        else:
            msg = f"{type(e).__name__}: {e}"
        lines.append(traceback.format_exc())
        log.error("upload %s failed: %s", run_id, msg)
        try:
            _finish(run_id, status="failed", step="Stopped", error=msg, cost_usd=cost, log="\n".join(lines))
            with SessionLocal() as db:
                run = db.get(Run, run_id)
                user = db.scalar(select(User).where(User.username == run.started_by))
                audit.write(db, user, "policy.extraction_failed", f"{run.filename} (${cost or 0:.4f}): {msg[:200]}")
                db.commit()
        except Exception:
            log.exception("upload %s: could not save the failure", run_id)
    finally:
        if original_call is not None:
            llm.call_json = original_call
        if llm is not None:
            llm.set_backend(None)
        _live.pop(run_id, None)
        RUN_LOCK.release()


def run_out(run: Run) -> dict:
    live = _live.get(run.run_id) if run.status in ("queued", "running") else None
    return {"run_id": run.run_id, "status": run.status,
            "progress": live["progress"] if live else run.progress, "step": live["step"] if live else run.step,
            "record_id": run.record_id, "error": run.error, "mode": run.mode, "cost_usd": run.cost_usd}


def fail_stale_runs(db) -> int:
    """On start: a run still 'running' was cut off by a restart."""
    n = 0
    for run in db.scalars(select(Run).where(Run.status.in_(("queued", "running")))):
        run.status, run.step, run.error = "failed", "Stopped", "The backend was restarted during this run. Upload again."
        n += 1
    db.commit()
    return n