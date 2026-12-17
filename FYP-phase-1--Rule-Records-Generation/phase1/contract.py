"""PHASE 1 CONTRACT (typed/v1): the ONE list of fields a criterion's `parameters` may hold, per criterion type.

Why this file exists: before it, the field names were typed by hand in four places (the extraction prompt, the reference
examples, the reviewer prompt, the fixer prompt) and the sorter read only some of them, so a number the model wrote could be
lost on the way to the matcher. Now:
  - the extraction prompt text is BUILT from TYPES below (prompt_rules()),
  - the verifier checks every criterion against TYPES (problems()),
  - the typed sorter (phase1/typed_sort.py) reads exactly these fields,
  - tests/test_contract.py fails if a field here has no reader in the typed sorter, or the sorter reads a field not listed here.
Change a field here, and all of them see it. Any change needs a new VERSION and Sakina's check of the "feeds" column
(the matcher parameter the field ends up in, see FYP-Phase2-Matcher/contracts/sorted_record_format.md).

Plain code, free to run. No model call."""
from __future__ import annotations

import re

VERSION = "typed/v1"

STR, NUM, INT, BOOL, STRS, LISTS, DICTS = "str", "num", "int", "bool", "strs", "lists", "dicts"
EXCUSES = ("intolerance", "contraindication", "adverse_effect")
TIMINGS = ("current", "before_request")
ENUMS = {"excused_by": EXCUSES, "timing": TIMINGS}
# the PDF's own word for "measured before treatment" is accepted for a lab test and read as before_request (the model copies the PDF; no reason to reject it)
LAB_TIMING_ALIASES = ("pre-treatment", "pre_treatment", "pretreatment", "baseline", "before treatment", "before_treatment")

# field -> (kind, plain meaning for the model, the matcher parameter it feeds; "-" = kept for people, the matcher does not read it)
COMMON = {
    "needs_human": (STR, "ONLY when the policy words something no number or list can check (for example \"high-dose\", \"as determined by the "
                         "prescriber\"): one short sentence saying what a person has to judge. The matcher then asks for manual review.", "-"),
    "examples": (STRS, "names the policy gives as examples (\"e.g.\", \"such as\"), copied exactly as written", "-"),
    "effective_from": (STR, "the date text of a prefix such as \"Effective 4/1 or after:\" (the prefix is not part of the requirement)", "-"),
}

_DRUGS = (STRS, "drug or drug-class names, ONE of which satisfies the requirement, copied as the policy writes them", "drugs")
_REGIMENS = (LISTS, "acceptable regimens; each regimen is a list of drugs that must be used TOGETHER, e.g. [[\"high-dose ICS\", \"LABA\"]]", "drugs")
_MONTHS = (NUM, "required length of use in months, exactly as the policy states it (3-month trial = 3); leave out when the policy states no length", "min_days")
_EXCUSED = (STRS, "what excuses the requirement when the sentence says \"unless ...\" / \"or contraindicated\" / \"or intolerance\": any of "
                  "intolerance, contraindication, adverse_effect. Keep the WHOLE sentence in ONE criterion and put the exception here; "
                  "never make the exception its own criterion or an ANY alternative.", "intolerance_counts")

# criterion_type -> check the sorter gives it, the fields it may carry, and which of them one must be present (unless needs_human)
TYPES = {
    "step_therapy": {"check": "prior_therapy", "needs_one_of": ("drugs_any_of", "regimens"), "fields": {
        "drugs_any_of": _DRUGS, "regimens": _REGIMENS, "min_duration_months": _MONTHS,
        "at_max_dose": (BOOL, "true ONLY when the policy says maximum / maximally indicated / highest dose. Never for the word \"high-dose\"", "at_max_dose"),
        "high_dose": (BOOL, "true when the policy says \"high-dose\" (or \"medium- or high-dose\") and gives no number for it. The checker then asks a person to confirm the dose level it used", "at_max_dose"),
        "min_count": (INT, "how many of the listed drugs must have been tried (default 1)", "min_count"),
        "lookback_months": (NUM, "only drug use within this many months before the request counts", "lookback_days"),
        "excused_by": _EXCUSED,
        "list_is_closed": (BOOL, "true when the policy's list is complete (\"i.e.\", \"one of the following\"), false when it only gives examples", "-")}},
    "prior_biologic_exposure": {"check": "prior_therapy", "needs_one_of": ("drugs_any_of", "classes"), "fields": {
        "drugs_any_of": _DRUGS, "classes": (STRS, "drug classes, ONE of which satisfies the requirement", "drugs"),
        "min_duration_months": _MONTHS, "min_count": (INT, "how many must have been used (default 1)", "min_count"),
        "lookback_months": (NUM, "only use within this many months before the request counts", "lookback_days")}},
    "currently_on_drug": {"check": "current_therapy", "needs_one_of": ("drugs_any_of",), "fields": {
        "drugs_any_of": _DRUGS, "min_duration_months": _MONTHS,
        "timing": (STR, "current = the patient takes it now; before_request = the policy says the patient previously received it", "before_request_only"),
        "excused_by": (STRS, "what excuses the requirement (intolerance, contraindication, adverse_effect)", "waiver_if_intolerant")}},
    "required_concomitant_therapy": {"check": "current_therapy", "needs_one_of": ("drugs_any_of", "regimens"), "fields": {
        "drugs_any_of": _DRUGS, "regimens": _REGIMENS, "min_duration_months": _MONTHS,
        "excused_by": (STRS, "what excuses the requirement (intolerance, contraindication, adverse_effect)", "waiver_if_intolerant")}},
    "combination_exclusion": {"check": "no_concurrent_drug", "needs_one_of": ("excluded_drugs", "excluded_classes"), "fields": {
        "excluded_drugs": (STRS, "drugs that must NOT be used together with the requested drug", "drugs"),
        "excluded_classes": (STRS, "drug classes that must NOT be used together", "drugs"),
        "allowed_drugs": (STRS, "drugs the policy says ARE allowed together", "allowed"),
        "list_is_closed": (BOOL, "true when the policy's list is complete (\"i.e.\"), false when only examples (\"e.g.\")", "-")}},
    "prescriber_specialty": {"check": "prescriber_specialty", "needs_one_of": ("accepted_specialties",), "fields": {
        "accepted_specialties": (STRS, "accepted prescriber specialties, e.g. rheumatologist", "nucc"),
        "consultation_allowed": (BOOL, "true when \"in consultation with\" such a specialist is accepted", "-")}},
    "age_requirement": {"check": "age", "needs_one_of": ("age_years_min", "age_years_max"), "fields": {
        "age_years_min": (NUM, "minimum age in years (\"18 years or older\" = 18)", "value"),
        "age_years_max": (NUM, "maximum age in years. A range such as 18 to 65 is TWO criteria, one with a minimum and one with a maximum", "value"),
        "exclusive": (BOOL, "true for \"older than\" / \"younger than\" (the number itself does not qualify)", "op")}},
    "screening_or_lab": {"check": "lab_threshold", "needs_one_of": ("lab_test",), "fields": {
        "lab_test": (STR, "the test or measure named by the policy", "measure"),
        "value_min": (NUM, "lowest accepted value", "value"), "value_max": (NUM, "highest accepted value", "value_max"),
        "unit": (STR, "unit exactly as the policy writes it", "unit"), "timing": (STR, "current = the latest value counts; before_request = the value measured before treatment starts (\"pre-treatment\", \"baseline\")", "timing"),
        "upper_limit_stated": (BOOL, "false when the policy mentions an upper limit but gives no number", "upper_limit_unstated"),
        "min_pct_increase": (NUM, "bronchodilator test: minimum percent increase, when the PDF states it", "min_pct_increase"),
        "min_ml_increase": (NUM, "bronchodilator test: minimum increase in mL, when the PDF states it", "min_ml_increase"),
        "waived_below_age": (NUM, "bronchodilator test: the mL rule does not apply below this age, when the PDF states it", "ml_rule_waived_below_age")}},
    "procedure_requirement": {"check": "procedure", "needs_one_of": ("procedure",), "fields": {
        "procedure": (STR, "the procedure or test named by the policy", "procedure")}},
    "dosing_per_fda_label": {"check": "dosing", "needs_one_of": (), "fields": {
        "max_dose_mg": (NUM, "maximum dose in mg", "max_dose_mg"), "max_dose_mg_per_kg": (NUM, "maximum dose in mg per kg", "-"),
        "max_dose_mg_per_m2": (NUM, "maximum dose in mg per m2 body surface", "-"), "dose_min_mg": (NUM, "minimum dose in mg, only when stated", "-"),
        "frequency": (STR, "frequency exactly as the policy says, e.g. \"every 4 weeks\"", "min_interval_days"),
        "route": (STR, "one word such as subcutaneous or intravenous", "-"),
        "bands": (DICTS, "dose depends on weight or age: one object per band with weight_kg_min / weight_kg_max or age_years_min / age_years_max, dose, vials", "-"),
        "options": (DICTS, "several separate dose and frequency pairs: one object per pair", "-"),
        "dose_determination": (STR, "when the dose depends on a table the text only refers to (weight, IgE, age), say so here", "-")}},
    "positive_clinical_response": {"check": "response", "needs_one_of": (), "fields": {
        "measures": (STRS, "ONLY a score or test the policy itself names (CDAI, ACT, FEV1 ...), exactly as written. When the policy names none (\"improved\", \"responding to therapy\"), leave it out; do not add needs_human for that", "measures"),
        "response_wording": (STR, "the policy's own words for a positive response", "-")}},
    "attestation": {"check": "attestation", "needs_one_of": (), "fields": {
        "attestation_text": (STR, "what the prescriber must attest to", "-")}},
    "diagnosis": {"check": "diagnosis", "needs_one_of": (), "fields": {
        "severity_wording": (STR, "severity words from the policy, e.g. moderately to severely active", "severity_rule"),
        "min_duration_months": (NUM, "required length of the diagnosis in months, when stated", "min_duration_days")}},
    "event_count": {"check": "event_count", "needs_one_of": ("event",), "fields": {
        "event": (STR, "what is counted: steroid course, emergency visit, inpatient stay, urgent care, exacerbation", "events"),
        "min_count": (INT, "how many events are required", "min_count"),
        "lookback_months": (NUM, "events within this many months before the request count", "lookback_days"),
        "min_duration_days": (NUM, "minimum length of one event in days, e.g. a steroid course of at least 3 days", "min_duration_days")}},
    "other": {"check": "other", "needs_one_of": (), "fields": {
        "verbatim": (STR, "the PDF sentence this criterion could not be turned into a field; always needs a person", "-")}},
}


def allowed_fields(criterion_type: str) -> dict:
    return {**COMMON, **TYPES.get(criterion_type, {}).get("fields", {})}


def _blank(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _kind_ok(kind: str, v) -> bool:
    if kind == STR:
        return isinstance(v, str)
    if kind == NUM:
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if kind == INT:
        return isinstance(v, int) and not isinstance(v, bool)
    if kind == BOOL:
        return isinstance(v, bool)
    if kind == STRS:
        return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)
    if kind == LISTS:
        return isinstance(v, list) and all(isinstance(x, list) and x and all(isinstance(y, str) and y.strip() for y in x) for x in v)
    if kind == DICTS:
        return isinstance(v, list) and all(isinstance(x, dict) for x in v)
    return False


def problems(criterion: dict) -> list[tuple[str, str]]:
    """(kind, plain sentence) for everything in this criterion's parameters that breaks the contract. Empty values are ignored (treated as absent)."""
    ctype = criterion.get("criterion_type")
    params = criterion.get("parameters") or {}
    if ctype not in TYPES:
        return [("unknown_type", f"criterion_type '{ctype}' has no contract")]
    if not isinstance(params, dict):
        return [("bad_value", "parameters is not an object")]
    spec, out = allowed_fields(ctype), []
    for key, val in params.items():
        if _blank(val):
            continue
        if key not in spec:
            out.append(("unknown_field", f"'{key}' is not a field of {ctype}; allowed: {', '.join(sorted(spec))}"))
            continue
        kind = spec[key][0]
        if not _kind_ok(kind, val):
            out.append(("bad_value", f"'{key}' must be {kind}, got {str(val)[:60]}"))
        elif key in ENUMS:
            vals = val if isinstance(val, list) else [val]
            if ctype == "screening_or_lab" and key == "timing":
                vals = ["before_request" if str(x).lower() in LAB_TIMING_ALIASES else x for x in vals]
            bad = [x for x in vals if x not in ENUMS[key]]
            if bad:
                out.append(("bad_value", f"'{key}' may only hold {', '.join(ENUMS[key])}; got {', '.join(map(str, bad))}"))
    present = {k for k, v in params.items() if not _blank(v)}
    need = TYPES[ctype]["needs_one_of"]
    if need and not (present & set(need)) and "needs_human" not in present:
        out.append(("missing_field", f"{ctype} needs at least one of: {', '.join(need)} (or needs_human with a reason)"))
    if ctype == "other" and "needs_human" not in present:
        out.append(("missing_field", "an 'other' criterion always needs needs_human with a reason"))
    return out


# ---- what the sentence says that the fields must also say (the text-versus-fields check) ------------------------------
_NUMWORD = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
_LENGTH = re.compile(r"\b(\d+(?:\.\d+)?|" + "|".join(_NUMWORD) + r")[\s-]*(?:consecutive\s+)?(day|week|month)s?\b", re.I)
_LOOKBACK_CONTEXT = re.compile(r"(within|in|during|over)\s+the\s+(past|last|previous)\s*$|(past|last|previous|prior)\s*$|within\s*$", re.I)
_EXCEPTION = re.compile(r"\b(unless|except|excluding)\b.{0,80}?(contraindicat|intoleran|adverse|side effect|allerg)|"
                        r"(contraindicat|intoleran)\w*\s+(to|of|for)\b|or\s+(contraindicat|intoleran)|intolerable side effect", re.I)
_MAX_WORD = re.compile(r"\bmaxim(al|um|ally)\b|\bhighest (tolerated )?dose\b", re.I)
_HIGH_WORD = re.compile(r"\bhigh[- ]?dose\b", re.I)
_DOSE_WORD = re.compile(_MAX_WORD.pattern + "|" + _HIGH_WORD.pattern, re.I)
_LENGTH_FIELDS = {"step_therapy": "min_duration_months", "prior_biologic_exposure": "min_duration_months",
                  "currently_on_drug": "min_duration_months", "required_concomitant_therapy": "min_duration_months",
                  "diagnosis": "min_duration_months"}


def _days(n: str, unit: str) -> float:
    v = float(_NUMWORD.get(n.lower(), n)) if not n.replace(".", "").isdigit() else float(n)
    return v * {"day": 1, "week": 7, "month": 30}[unit.lower()]


def sentence_problems(criterion: dict) -> list[tuple[str, str]]:
    """What the criterion's own sentence says that its fields do not (a number, an exception, a dose word). Code only."""
    ctype, desc = criterion.get("criterion_type"), str(criterion.get("description") or "")
    params = {k: v for k, v in (criterion.get("parameters") or {}).items() if not _blank(v)}
    out = []
    if "needs_human" in params:
        return out      # the model said a person must judge this sentence: nothing to compare
    field = _LENGTH_FIELDS.get(ctype)
    if field:
        trial = [m for m in _LENGTH.finditer(desc) if not _LOOKBACK_CONTEXT.search(desc[:m.start()].rstrip()[-20:] + " ")]
        if trial:
            stated = _days(trial[0].group(1), trial[0].group(2))
            have = params.get(field)
            if have is None:
                out.append(("length_not_in_fields", f"the sentence says '{trial[0].group(0)}' but {field} is empty, so the matcher would accept any length"))
            elif abs(float(have) * 30 - stated) > max(3.0, 0.1 * stated):
                out.append(("length_differs", f"the sentence says '{trial[0].group(0)}' but {field} is {have}"))
    if ctype in ("step_therapy", "currently_on_drug", "required_concomitant_therapy") and _EXCEPTION.search(desc) and not params.get("excused_by"):
        out.append(("exception_not_in_fields", "the sentence names a contraindication / intolerance exception but excused_by is empty"))
    if ctype == "step_therapy":
        if _MAX_WORD.search(desc) and not params.get("at_max_dose"):
            out.append(("dose_word_not_in_fields", "the sentence says maximum dose but at_max_dose is not set"))
        elif _HIGH_WORD.search(desc) and not (params.get("high_dose") or params.get("at_max_dose")):
            out.append(("dose_word_not_in_fields", "the sentence says high-dose but high_dose is not set"))
        if params.get("at_max_dose") and not _MAX_WORD.search(desc) and _HIGH_WORD.search(desc):
            out.append(("dose_field_mismatch", "the sentence says high-dose, not maximum dose: use high_dose, not at_max_dose"))
    return out


def prompt_rules() -> str:
    """The parameter rules for the extraction prompt, built from TYPES (never typed by hand)."""
    lines = ["PARAMETER CONTRACT (typed/v1). `parameters` may hold ONLY the fields listed for the criterion's type. Any other key is rejected and "
             "the criterion is sent back. Use exactly these names. Leave a field out when the policy does not state it; never write null, "
             "empty lists or empty strings; never invent a number the policy does not state.",
             "- Every number in a requirement's sentence (length of use, dose, count, age) must be written in its field. A sentence with "
             "\"unless contraindicated\" or \"or intolerance\" stays ONE criterion with the exception in excused_by.",
             "- Wording that no number or list can check (\"as determined by the prescriber\", \"clinically significant\", \"improved\") "
             "goes in needs_human as one short sentence. Do not guess a threshold.",
             "- Dose words: \"maximum / maximally indicated\" -> at_max_dose. \"high-dose\" is NOT the maximum dose -> high_dose (no needs_human; the "
             "checker asks a person to confirm the dose level). A dose number the PDF states goes in its own field.",
             "- A positive-response line with no score named in the PDF (\"improved\", \"responding to therapy\") gets no measures and no needs_human: "
             "the checker then uses its cited default score and asks a person to confirm it.",
             "- needs_human is NOT for a qualifier inside an exception: \"unless contraindicated or clinically significant adverse effects are "
             "experienced\" is fully written by excused_by, so add no needs_human for \"clinically significant\". Do not add needs_human either "
             "when the policy gives the list of drugs that satisfies the line (\"e.g., ...\"): write those drugs in drugs_any_of / examples. "
             "Words like \"FDA-approved\" or \"systemic targeted\" in front of a drug group only say which drugs count: they are not a number, so add no needs_human for them.",
             f"- Fields allowed on every criterion: " + "; ".join(f"{k} ({v[0]}): {v[1]}" for k, v in COMMON.items()), ""]
    for ctype, spec in TYPES.items():
        fields = "; ".join(f"{k} ({v[0]}): {v[1]}" for k, v in spec["fields"].items())
        need = f" At least one of: {', '.join(spec['needs_one_of'])}." if spec["needs_one_of"] else ""
        lines.append(f"- {ctype}: {fields or 'no fields'}.{need}")
    return "\n".join(lines) + "\n"


def names_only() -> str:
    """Compact list of the allowed field names per type, for the reviewer and fixer prompts (built from TYPES, never typed by hand)."""
    common = ", ".join(COMMON)
    lines = [f"- {t}: " + ", ".join(spec["fields"]) for t, spec in TYPES.items()]
    return ("ALLOWED parameter fields per criterion_type (typed/v1; any other key is rejected). On every type also: " + common + ".\n" + "\n".join(lines)
            + "\nNumbers of a requirement's sentence (length of use in months, dose word, count, age) belong in these fields; an exception "
              "(\"unless contraindicated\", \"or intolerance\") belongs in excused_by of the SAME criterion. at_max_dose means ONLY maximum / maximally "
              "indicated dose; \"high-dose\" is high_dose, never at_max_dose, and is not an error. A measure the PDF does not name is not a field.")


def fields_with_feeds() -> dict[str, set]:
    """{field: {matcher parameter names}} over all types, for the test that the typed sorter reads every field."""
    out: dict[str, set] = {}
    for spec in TYPES.values():
        for k, v in spec["fields"].items():
            out.setdefault(k, set()).add(v[2])
    for k, v in COMMON.items():
        out.setdefault(k, set()).add(v[2])
    return out
