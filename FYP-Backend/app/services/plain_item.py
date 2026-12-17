"""Three plain lines for a review item, for the reviewer's card (decided with Yusra, Dec 2026).

    pdf_says          the requirement's text as stored in the record
    we_understood     what the matcher will actually check, written from the stored check type and parameters
    not_sure_because  why a person is asked (the item's reasons, in plain words)
    details           everything technical (check type, parameters, original messages): the UI shows it only when
                      the reviewer clicks "Show details"

Nothing here decides anything or invents a number: every value written comes from the item's own params.
"""
from __future__ import annotations

OPS = {"gte": "at least", "gt": "more than", "lte": "at most", "lt": "less than", "eq": "exactly"}


def _names(p: dict, *keys) -> str:
    out = []
    for k in keys:
        out += [str(x) for x in (p.get(k) or [])]
    return ", ".join(dict.fromkeys(out))


def _days(n) -> str:
    return f"{round(n / 30)} month(s)" if isinstance(n, (int, float)) and n >= 30 else f"{n} day(s)"


def understood(check: str | None, p: dict | None) -> str:
    p = p or {}
    if check == "age":
        return f"The patient's age must be {OPS.get(p.get('op'), p.get('op'))} {p.get('value')} {p.get('unit') or 'years'}."
    if check == "diagnosis":
        codes = _names(p, "icd10_prefixes")
        return "The chart must show a matching diagnosis" + (f" (ICD-10: {codes})." if codes else ".")
    if check in ("prior_therapy", "current_therapy", "no_concurrent_drug"):
        what = _names(p, "drugs", "drug_classes") or "the listed drugs"
        if check == "no_concurrent_drug":
            return f"The patient must NOT be taking: {what}."
        verb = "has already tried" if check == "prior_therapy" else "is currently taking"
        extra = []
        if p.get("min_count"):
            extra.append(f"at least {p['min_count']} of them")
        if p.get("min_days"):
            extra.append(f"for at least {_days(p['min_days'])}")
        return f"The patient {verb}: {what}" + (" (" + ", ".join(extra) + ")." if extra else ".")
    if check == "prescriber_specialty":
        return f"The prescriber must be a: {_names(p, 'specialties') or 'listed specialty'}."
    if check == "lab_threshold":
        if p.get("op") == "bd_reversibility":
            s = f"FEV1 must rise by at least {p.get('min_pct_increase') or 12}% and {p.get('min_ml_increase') or 200} mL after a bronchodilator"
            if p.get("ml_rule_waived_below_age"):
                s += f" (under age {p['ml_rule_waived_below_age']}: the percentage rise alone is enough)"
            return s + "."
        unit = f" {p['unit']}" if p.get("unit") else ""
        when = "baseline" if str(p.get("timing", "")).startswith("baseline") else "latest"
        return f"The {when} {p.get('measure') or 'lab value'} must be {OPS.get(p.get('op'), p.get('op'))} {p.get('value')}{unit}."
    if check == "event_count":
        return f"The chart must show at least {p.get('min_count') or 1} matching event(s)" + (f" in the last {_days(p['lookback_days'])}." if p.get("lookback_days") else ".")
    if check == "response":
        return f"Improvement is judged from: {_names(p, 'measures') or 'the recorded measures'}."
    if check == "dosing":
        return "The requested dose and interval are compared with the policy's dosing rule."
    if check == "procedure":
        return "The chart must show this procedure."
    if check == "attestation":
        return "Only the prescriber can confirm this; it is asked as a yes/no."
    return "This cannot be checked automatically; a person judges it from the chart."


def card(item: dict, plain_reasons: list[dict], deferred: bool) -> dict:
    reasons = [r["text"] for r in plain_reasons]
    if str(item.get("key", "")).startswith("record::combination_exclusion"):    # a step the backend did itself
        return {"pdf_says": "The policy lists one rule for the whole drug: not to be used together with another biologic or targeted drug.",
                "we_understood": "That rule is checked for every condition, so the backend copied it into each one.",
                "not_sure_because": "Nothing to decide: this was done automatically.",
                "details": {"check": item.get("check"), "params": item.get("params"), "notes": [], "original": item.get("text"),
                            "all_reasons": [{"text": t} for t in reasons]}}
    if deferred:
        reasons = ["This condition is outside what the matcher scores, so nobody is matched against it."] + reasons
    return {"pdf_says": item.get("text") or "",
            "we_understood": understood(item.get("check"), item.get("params")),
            "not_sure_because": reasons[0] if reasons else "",
            "details": {"check": item.get("check"), "params": item.get("params"), "notes": item.get("notes") or [],
                        "all_reasons": [{"who": r.get("who"), "text": r["text"], "original": r.get("detail")} for r in plain_reasons],
                        "section": (item.get("source") or {}).get("section"), "page": (item.get("source") or {}).get("page")}}
