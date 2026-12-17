"""The conversational "Correct" on a review item (the reviewer talks, the AI fixes or asks).

How one message is handled (nothing is saved on the rule record until the reviewer presses Apply):
  1. CLARIFY  one small AI call reads the conversation and decides: ask the reviewer one short question, or write one clear
              instruction for Yusra's fixer. The REVIEWER IS THE AUTHORITY: a value the PDF text does not contain is not a
              reason to refuse. It is applied and marked "reviewer decision, not stated in the policy" (override). The AI asks
              at most one short question, never repeats it, and only when it cannot tell what to change or the value is impossible.
  2. FIX      Yusra's fixer (phase1/coordinator.chat_fix -> fixer.propose) edits her Phase 1 draft of the condition. The
              reviewer's decision goes in through her own "rules decided by the staff" channel, which tells the model to follow
              it over its own preferences. Her guards still run (valid shape, nothing else rewritten, exact PDF wording, page present).
  3. RE-SORT  the fixed draft goes through the same sorter the upload uses (services/sorting.py), and only THIS line's new
              check + params are taken from the result.
  4. PROPOSE  the reviewer sees "before" and "after" in plain words. Apply saves it exactly like the old Correct button did
              (corrected_check + corrected_params on the review item), so approval, make_version and the matcher are unchanged.

Uses real OpenAI calls (LLM_MODE=openai), the same model, prices and spending cap as a policy upload. Phase 1 code is not edited.
"""
import copy
import os
import re
from functools import lru_cache
from pathlib import Path

from .. import config
from ..errors import ApiError
from . import corrections as corr
from . import extraction as ex
from . import plain_item
from . import records as rsvc
from . import sorting

CLARIFY_SYSTEM = """You help a knowledge-base REVIEWER correct ONE requirement line of an insurance rule record that an AI drafted from a payer policy PDF.
You get: the policy's SOURCE TEXT for the condition, the line as stored (its wording and what the system will check), and the conversation so far.
The reviewer is the authority. If the reviewer tells you what the line should be, you DO it, even when the source text does not contain it.
Decide what to do with the reviewer's latest message. Return ONLY this JSON:
{"action": "ask" or "fix", "question": "...", "instruction": "...", "summary": "...", "not_in_policy": true or false}
- "fix" (the normal case): the reviewer says what is wrong or what the line should be.
  "instruction" = ONE precise instruction for the fixer that edits the draft. It must contain the COMPLETE correction wanted so far (combine the reviewer's earlier messages in this chat with the latest one), with drug names, numbers and durations exactly as the reviewer gave them.
  "summary" = one short plain sentence saying what you will change.
  "not_in_policy" = true when the correction uses a number, drug, time frame or requirement that the SOURCE TEXT does not contain (the reviewer is deciding it themselves); otherwise false. Never refuse because of this.
- "ask": only when you truly cannot tell what to change (two readings are possible, or the message is about another line), or the value is impossible for what it measures (for example an ACT score of 0.37: the ACT runs 5 to 25).
  "question" = ONE short, plain question. Ask at most one question per topic: if the assistant already asked about this in the conversation, or the reviewer repeats or insists, do NOT ask again: use "fix".
- If the reviewer asks a question instead of asking for a change, answer it briefly from the SOURCE TEXT in "question", with action "ask".
Rules: only ONE line is corrected; never plan changes to other lines. Do not lecture and do not ask the reviewer to justify a decision."""

NOT_ALLOWED_STATES = ("approve", "reject")


def _plain(check, params) -> str:
    return plain_item.understood(check, params)


def _history_text(rows) -> str:
    return "\n".join(f"{'Reviewer' if r.role == 'user' else 'Assistant'}: {r.text}" for r in rows[-12:])


@lru_cache(maxsize=4)
def _doc(pdf_path: str, payer_id: str, names: tuple):
    """Yusra's reader, run again on the stored PDF. The reader normally asks the AI once to list the condition names;
    here that answer is the names already in the record, so reading costs nothing and finds the same conditions and ids."""
    _, _, llm, reader = ex.phase1()

    def names_only(system, user, stage):
        if stage != "discover_indications":
            raise RuntimeError(f"unexpected AI call while re-reading the PDF: {stage}")
        return {"indications": [{"indication_name": n, "heading_quote": n} for n in names]}, 0, 0
    llm.set_backend(names_only)
    try:
        return reader.read(pdf_path, payer_id)
    finally:
        llm.set_backend(None)


def ready():
    """Real AI is needed. Returns the loaded Phase 1 pieces, or raises a plain-language 409."""
    if config.LLM_MODE != "openai":
        raise ApiError(409, "CHAT_OFF", "The correction chat uses the real AI, so it needs LLM_MODE=openai in the backend's .env "
                                        f"(it is '{config.LLM_MODE}' now). Set it and restart the backend.")
    if not os.environ.get("OPENAI_API_KEY"):
        raise ApiError(409, "NO_API_KEY", "LLM_MODE=openai but OPENAI_API_KEY is not set in the backend's .env.")
    try:
        model, p_in, p_out = ex.model_prices()
    except ex.UploadRefused as e:
        raise ApiError(e.status, e.code, e.message)
    coordinator, _, llm, _ = ex.phase1()
    from phase1 import fixer          # importable now that phase1() put her folder on sys.path
    llm.set_backend(None)
    llm.MODEL, llm.PRICE_IN_PER_M, llm.PRICE_OUT_PER_M = model, p_in, p_out
    llm.reset()                       # the spending cap (MAX_SPEND_USD) applies per message, like per upload
    return coordinator, fixer, llm


def _find_indication(original: dict, indication_id: str):
    for n, ind in enumerate(original.get("indications") or []):
        if ind.get("indication_id") == indication_id:
            return n, ind
    return None, None


def _target_leaf(sorted_rec: dict, key: str):
    for ind in sorted_rec["indications"]:
        for cs in ind["criteria_sets"]:
            for lf in rsvc.leaves(cs["root"]):
                if lf.get("key") == key:
                    return lf
    return None


def _only_this_line(diff: list[str], cid: str) -> list[str]:
    """Diff lines that touch anything other than a wording or parameter change of the one criterion being corrected."""
    other = []
    for line in diff:
        m = re.match(r"^(PARAMS|WORDING)\s+(.+?):", line)
        if not (m and m.group(2) == cid):
            other.append(line)
    return other


def _ask(text: str) -> dict:
    return {"text": text, "proposal": None}


def respond(record, item, history, llm_parts) -> dict:
    """The AI's answer to the reviewer's latest message (already last in `history`): {"text", "proposal" or None}."""
    coordinator, fixer, llm = llm_parts
    cid = (item.item_json or {}).get("criterion_id")
    ind_id = item.criterion_key.split("|")[0]
    original = record.original_json or {}
    n, ind_json = _find_indication(original, ind_id)
    if cid is None or ind_json is None:
        return _ask("I can't edit this line with the chat: it is not tied to one requirement of the draft. "
                    "Approve it, or reject it and upload the policy again.")
    if not record.pdf_path or not Path(record.pdf_path).is_file():
        return _ask("The policy PDF for this record is not on the server, so I can't read the policy text to fix this line.")
    j = item.item_json or {}
    try:
        doc = _doc(record.pdf_path, ex.payer_parts(record.payer)[0],
                   tuple(i.get("indication_name") for i in original.get("indications") or []))
        ind = next(i for i in doc.indications if i.indication_id == ind_id)
    except Exception as e:      # PDF can't be read again, or the condition is not found in it
        what = "find this condition's section in the policy PDF again" if isinstance(e, StopIteration) else f"read the policy PDF again ({type(e).__name__})"
        return _ask(f"I couldn't {what}, so I can't fix this line from here.")

    # 1. clarify or instruct
    user = (f"SOURCE TEXT of the condition ({ind.name}):\n{ind.text}\n\n"
            f"THE LINE AS STORED:\n  wording: {j.get('text')}\n  what the system will check: {_plain(j.get('check'), j.get('params'))}\n"
            f"  flagged because: {'; '.join(j.get('reasons') or []) or 'not stated'}\n\nCONVERSATION:\n{_history_text(history)}")
    try:
        step = llm.call_json(CLARIFY_SYSTEM, user, stage="review_chat[clarify]", max_tokens=1500, effort="low")
    except llm.SpendCapExceeded as e:
        return _ask(f"I stopped before calling the AI because of the spending cap ({e}).")
    except Exception as e:
        return _ask(f"The AI's answer couldn't be used ({type(e).__name__}). Please send your message again.")
    if step.get("action") != "fix" or not str(step.get("instruction") or "").strip():
        return _ask(str(step.get("question") or "Can you say what the line should say instead?").strip())

    # 2. the fixer (Yusra's code), on a copy of her Phase 1 draft
    draft = coordinator.Draft(record=copy.deepcopy(original), doc=doc)
    override = bool(step.get("not_in_policy"))
    instruction = step["instruction"].strip()
    review = draft.record.setdefault("review", {})
    review["staff_rules"] = ((review.get("staff_rules") or "") + "\n" if review.get("staff_rules") else "") + (
        f'- REVIEWER\'S DECISION for criterion "{cid}": {instruction}. The reviewer decides this themselves, so apply it exactly '
        "even if the source text does not contain it. Do not refuse, do not leave the draft unchanged for that reason.")
    feedback = (f'Correct ONLY the criterion with criterion_id "{cid}" (its description: "{j.get("text")}"). Do not change, add, '
                f"remove or move any other criterion.\nReviewer's decision: {instruction}")
    try:
        prop = coordinator.chat_fix(draft, ind_id, feedback)
    except llm.SpendCapExceeded as e:
        return _ask(f"I stopped before calling the AI because of the spending cap ({e}).")
    except Exception as e:
        return _ask(f"The fixer's answer couldn't be used ({type(e).__name__}). Try saying it a little differently.")
    note = (prop.note or "").strip()
    if not prop.ok:
        return _ask("I couldn't make that change safely: " + "; ".join(prop.problems) + (f" ({note})" if note else "")
                    + ". Try saying it a little differently.")
    if not prop.diff:
        return _ask("The fixer left the line unchanged" + (f": {note}" if note else ".")
                    + " Try saying exactly what the check should be, for example the drug, number or duration.")
    others = _only_this_line(prop.diff, cid)
    if others:
        return _ask("That edit would also change other lines (" + "; ".join(o[:90] for o in others[:3])
                    + "). I can only correct this one line here. Can you say it only about this line?")

    # 3. re-sort the fixed draft with the upload's own sorter; take this line's new check + params
    fixed = copy.deepcopy(original)
    fixed["indications"][n] = prop.after
    try:
        sorted_rec, _ = sorting.sort_record(fixed, record.base_id or rsvc.base_of(record.record_id), Path(record.pdf_path).name)
    except Exception as e:
        return _ask(f"The fix was made but the sorter couldn't read it ({type(e).__name__}), so I can't show the new check.")
    leaf = _target_leaf(sorted_rec, item.criterion_key)
    if leaf is None:
        return _ask("After the fix I couldn't find this line again in the sorted record, so nothing was changed. "
                    "Try saying it a little differently.")
    new_check, new_params = leaf.get("check"), leaf.get("params") or {}
    if new_check == j.get("check") and new_params == (j.get("params") or {}):
        return _ask("That would only change the wording in the draft; what the system checks would stay exactly the same. "
                    "What should the check be instead?")
    summary = str(step.get("summary") or note or "Here is the change I would make.").strip()
    return {"text": summary, "proposal": {
        "before": {"check": j.get("check"), "params": j.get("params"), "plain": _plain(j.get("check"), j.get("params"))},
        "after": {"check": new_check, "params": new_params, "plain": _plain(new_check, new_params)},
        "override": override, "note": note, "cost_usd": round(llm.spent(), 4)}}
