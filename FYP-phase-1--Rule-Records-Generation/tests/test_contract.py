"""Tests that keep the typed contract (phase1/contract.py) from drifting again. All free: no model call, no PDF.
The last group needs Sakina's repo next to this one (FYP-Phase2-Matcher) or MATCHER_DIR set; it is skipped otherwise."""
import glob
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from phase1 import contract, examples, fixer, prompts, reviewer, schema, typed_sort  # noqa: E402

OLD_KEYS = ["required_agents_any_of", "required_regimens", "required_agents", "required_duration_months", "agent_list_is_exhaustive",
            "min_agents_required", "qualifying_outcomes", "at_max_dose_required", "contraindication_excuses_trial", "min_trial_days"]


def crit(ctype, desc, **params):
    return {"node_type": "criterion", "criterion_id": "c", "criterion_type": ctype, "description": desc, "parameters": params}


# ---- one source of truth ------------------------------------------------------------------------------------------
def test_every_contract_type_is_a_schema_type_and_back():
    assert set(contract.TYPES) == set(schema.CRITERION_TYPES)


def test_every_field_with_a_matcher_target_has_a_reader_in_the_typed_sorter():
    src = (ROOT / "phase1" / "typed_sort.py").read_text(encoding="utf-8")
    for field, targets in contract.fields_with_feeds().items():
        if targets == {"-"}:
            continue   # kept for people: the matcher does not read it
        assert f'"{field}"' in src, f"contract field '{field}' feeds the matcher ({targets}) but typed_sort.py never reads it"


def test_typed_sorter_reads_no_field_the_contract_does_not_define():
    src = (ROOT / "phase1" / "typed_sort.py").read_text(encoding="utf-8")
    live = src.split("_DRUG_KEYS")[0]    # the part before the old-key converter
    read = set(re.findall(r'\bp\.get\("(\w+)"\)', live)) | set(re.findall(r'\bp\["(\w+)"\]', live))
    known = set(contract.fields_with_feeds())
    assert read <= known, f"typed_sort.py reads keys the contract does not define: {sorted(read - known)}"


def test_prompts_are_built_from_the_contract_and_carry_no_old_key_names():
    built = prompts.build_criteria_prompt({}, None)
    for name in ("drugs_any_of", "min_duration_months", "excused_by", "needs_human", "event_count"):
        assert name in built
    for text, label in ((built, "extraction"), (reviewer.REVIEW_SYSTEM, "reviewer"), (fixer.FAST_SYSTEM, "fixer fast"), (fixer.FIX_ADDENDUM, "fixer")):
        for old in OLD_KEYS:
            assert old not in text, f"the {label} prompt still names the old key '{old}'"


def test_orencia_unless_rule_exception_is_never_split():
    """Permanent test of the Orencia v2 bug: 'or contraindication' split off lost '3 months at maximum dose'."""
    built = prompts.build_criteria_prompt({}, None)
    assert "Never split such a sentence" in built and "excused_by" in built
    assert 'write every such "or" as an ANY group' not in built
    assert 'needs_human is NOT for a qualifier inside an exception' in built   # first real run: 2 redundant needs_human flags on "clinically significant adverse effects"
    assert 'write every such "or" as an ANY group' not in examples.EXAMPLES_INTRO


# ---- the validator ------------------------------------------------------------------------------------------------
def test_unknown_field_and_wrong_kind_are_rejected():
    c = crit("step_therapy", "Trial of methotrexate", drugs_any_of=["methotrexate"], required_regimens=[["x"]])
    assert [k for k, _ in contract.problems(c)] == ["unknown_field"]
    assert [k for k, _ in contract.problems(crit("age_requirement", "18 years or older", age_years_min="18"))] == ["bad_value"]
    assert contract.problems(crit("step_therapy", "Trial of X", drugs_any_of=["x"], excused_by=["because"]))[0][0] == "bad_value"


def test_empty_values_are_ignored_and_a_needed_field_is_required():
    assert contract.problems(crit("step_therapy", "Trial of X", drugs_any_of=["x"], examples=[], effective_from=None)) == []
    assert contract.problems(crit("step_therapy", "Trial of X"))[0][0] == "missing_field"
    assert contract.problems(crit("step_therapy", "Trial of X", needs_human="left to the prescriber")) == []
    assert contract.problems(crit("other", "Something"))[0][0] == "missing_field"


def test_numbers_exceptions_and_dose_words_of_the_sentence_must_be_in_fields():
    d = "Inadequate response to methotrexate for at least 3 months at the maximum dose, unless contraindicated"
    kinds = {k for k, _ in contract.sentence_problems(crit("step_therapy", d, drugs_any_of=["methotrexate"]))}
    assert kinds == {"length_not_in_fields", "exception_not_in_fields", "dose_word_not_in_fields"}
    ok = crit("step_therapy", d, drugs_any_of=["methotrexate"], min_duration_months=3, at_max_dose=True, excused_by=["contraindication"])
    assert contract.sentence_problems(ok) == [] and contract.problems(ok) == []
    wrong = crit("step_therapy", d, drugs_any_of=["methotrexate"], min_duration_months=6, at_max_dose=True, excused_by=["contraindication"])
    assert [k for k, _ in contract.sentence_problems(wrong)] == ["length_differs"]
    human = crit("step_therapy", d, needs_human="dose level is not a number")
    assert contract.sentence_problems(human) == []


def test_ages_and_lookbacks_are_not_mistaken_for_a_length_of_use():
    assert contract.sentence_problems(crit("step_therapy", "Patient 6 years of age or older tried X", drugs_any_of=["x"])) == []
    assert contract.sentence_problems(crit("step_therapy", "Tried X within the past 12 months", drugs_any_of=["x"], lookback_months=12)) == []


def test_every_reference_example_shown_to_the_model_is_valid_under_the_contract():
    bad = []
    for f in glob.glob(str(ROOT / "samples_rr" / "*.json")):
        rec = json.load(open(f, encoding="utf-8"))
        for ind in rec["indications"]:
            conv = examples.convert_indication(ind)

            def walk(n):
                if n.get("node_type") == "criterion":
                    bad.extend((n["criterion_id"], p) for p in contract.problems(n) + contract.sentence_problems(n))
                for c in n.get("children") or []:
                    walk(c)
                for c in (n.get("branches") or {}).values():
                    walk(c)
            for cs in conv["criteria_sets"]:
                walk(cs["root"])
    assert not bad, bad[:5]


# ---- the typed sorter (needs Sakina's repo) -------------------------------------------------------------------------
def _matcher_dir():
    for c in (os.environ.get("MATCHER_DIR"), str(ROOT.parent / "FYP-Phase2-Matcher")):
        if c and (Path(c) / "scripts" / "sort_criteria.py").is_file():
            return Path(c)
    return None


MATCHER = _matcher_dir()
needs_matcher = pytest.mark.skipif(MATCHER is None, reason="Sakina's repo (FYP-Phase2-Matcher) not found next to this one")


@pytest.fixture(scope="module")
def sorter():
    spec = importlib.util.spec_from_file_location("sort_criteria", MATCHER / "scripts" / "sort_criteria.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    return sc, sc.Vocab(str(MATCHER / "vocab" / "vocab.json"))


def sort_one(sorter, node, disease_name="Rheumatoid Arthritis"):
    sc, V = sorter
    node = dict(node, criterion_id=node.get("criterion_id", "c"))
    rec = {"contract": "typed/v1", "record_id": "x", "service": {"drug_name": "Orencia", "generic_name": "abatacept"}, "payer": {"payer_name": "p"},
           "indications": [{"indication_id": "ra", "indication_name": disease_name, "criteria_sets": [
               {"tier": "medically_necessary", "therapy_phase": "initial", "root": {"node_type": "group", "operator": "ALL", "children": [node]}}]}]}
    _, rows = typed_sort.sort_record_typed(rec, "x", "", sc, V, {})
    return rows[0]


@needs_matcher
def test_orencia_sentence_keeps_its_three_months_maximum_dose_and_exception(sorter):
    d = "Inadequate response to methotrexate for at least 3 months at the maximum dose, unless contraindicated"
    row = sort_one(sorter, crit("step_therapy", d, drugs_any_of=["methotrexate"], min_duration_months=3, at_max_dose=True, excused_by=["contraindication"]))
    p = row["params"]
    assert row["check"] == "prior_therapy" and p["min_days"] == 90 and p["at_max_dose"] is True and p["intolerance_counts"] is True
    assert "methotrexate" in p["drugs"] and "wording_flags" not in p   # still checked automatically ...
    assert row["needs_review"] and row["review_reasons"][0].startswith(typed_sort.CONFIRM)   # ... but the reviewer confirms the dose source first


@needs_matcher
def test_dose_word_flags_every_drug_without_a_dose_rule_not_only_unlisted_lists(sorter):
    row = sort_one(sorter, crit("step_therapy", "Trial of methotrexate, leflunomide or sulfasalazine at the maximum dose",
                                drugs_any_of=["methotrexate", "leflunomide", "sulfasalazine"], at_max_dose=True))
    assert row["needs_review"] and "leflunomide" in row["review_reasons"][0] and row["params"]["wording_flags"]
    ok = sort_one(sorter, crit("step_therapy", "Trial of methotrexate at the maximum dose", drugs_any_of=["methotrexate"], at_max_dose=True))
    assert "wording_flags" not in ok["params"]


@needs_matcher
def test_absent_field_means_no_limit_and_needs_human_means_manual_review(sorter):
    row = sort_one(sorter, crit("step_therapy", "Trial of methotrexate for at least 3 months", drugs_any_of=["methotrexate"]))
    assert row["params"]["min_days"] is None and row["params"]["at_max_dose"] is False and row["params"]["intolerance_counts"] is False
    h = sort_one(sorter, crit("positive_clinical_response", "Response as determined by the prescriber", needs_human="left to the prescriber"))
    assert h["needs_review"] and h["params"]["wording_flags"]


@needs_matcher
def test_age_range_is_two_criteria_and_exclusive_changes_the_operator(sorter):
    assert sort_one(sorter, crit("age_requirement", "18 years or older", age_years_min=18))["params"] == {"op": "gte", "value": 18, "unit": "years"}
    assert sort_one(sorter, crit("age_requirement", "Younger than 65", age_years_max=65, exclusive=True))["params"]["op"] == "lt"


@needs_matcher
def test_a_test_that_is_not_ige_never_borrows_the_ige_reader(sorter):
    row = sort_one(sorter, crit("screening_or_lab", "BSA involvement of at least 3 percent", lab_test="body surface area", value_min=3))
    assert row["params"].get("measure") != "IGE_TOTAL"


@needs_matcher
def test_event_count_goes_to_the_event_check(sorter):
    row = sort_one(sorter, crit("event_count", "Two or more systemic corticosteroid courses of at least 3 days in the past 12 months",
                                event="systemic corticosteroid course", min_count=2, lookback_months=12, min_duration_days=3), "Severe Asthma")
    p = row["params"]
    assert row["check"] == "event_count" and p["min_count"] == 2 and p["lookback_days"] == 365 and p["min_duration_days"] == 3


# ---- the verifier turns contract problems into findings the fixer can act on ------------------------------------------
def test_verifier_reports_contract_findings_as_errors_with_a_concrete_suggestion():
    from phase1 import llm, reader, verifier
    pdf = ROOT / "drug-payer_policies" / "Humana" / "orencia_humana.pdf"
    if not pdf.is_file():
        pytest.skip("policy PDF not available")
    llm.reset()
    llm.set_backend(lambda s, u, st: ({"indications": [{"indication_name": "Rheumatoid Arthritis (RA)", "heading_quote": "Rheumatoid Arthritis (RA)"}]}, 1, 1))
    doc = reader.read(str(pdf), "humana")
    ra = doc.indications[0]
    age_item = next(it for it in ra.items if it.text.startswith("The member must be at least 18"))
    node = {"node_type": "criterion", "criterion_id": "age", "criterion_type": "age_requirement", "criticality": "critical",
            "description": age_item.text, "source": {"page": age_item.page, "section": ra.name, "policy": None},
            "parameters": {"min_age": 18}}      # an old key name
    raw = {"indication_id": ra.indication_id, "indication_name": ra.name, "criteria_sets": [{"root": {"node_type": "group", "operator": "ALL", "children": [node]}}]}
    found = {f.kind: f for f in verifier.check_indication(raw, ra, doc)}
    assert found["contract_unknown_field"].severity == "error" and "age_years_min" in found["contract_unknown_field"].message
    assert found["contract_missing_field"].severity == "error"
    node["parameters"] = {"age_years_min": 18}
    assert not [f for f in verifier.check_indication(raw, ra, doc) if f.kind.startswith("contract_")]
    llm.set_backend(None)


@needs_matcher
def test_a_criterion_whose_parameters_are_null_does_not_crash_the_sorter(sorter):
    node = crit("attestation", "Prescriber attests the patient is stable")
    node["parameters"] = None
    assert sort_one(sorter, node)["check"] == "attestation"


@needs_matcher
def test_a_typed_record_with_a_foreign_key_is_flagged_for_a_person_not_silently_read(sorter):
    row = sort_one(sorter, crit("step_therapy", "Trial of methotrexate", drugs_any_of=["methotrexate"], required_regimens=[["x"]]))
    assert row["needs_review"] and row["review_reasons"][0].startswith("the record's fields do not follow the typed contract")
    copied = crit("combination_exclusion", "Not used with another biologic")
    copied["copied_from"] = "record exclusions: x"
    assert not any(r.startswith("the record's fields") for r in sort_one(sorter, copied)["review_reasons"])


@needs_matcher
def test_currently_on_the_requested_drug_never_counts_the_request_itself(sorter):
    """Found in the first real run: timing 'current' switched before_request_only off, so the request order alone would have met 'currently on Orencia'."""
    row = sort_one(sorter, crit("currently_on_drug", "Patient is currently on Orencia", drugs_any_of=["Orencia"], timing="current"))
    assert row["check"] == "current_therapy" and row["params"]["before_request_only"] is True
    prev = sort_one(sorter, crit("currently_on_drug", "Patient has previously received Orencia", drugs_any_of=["Orencia"], timing="before_request"))
    assert prev["params"]["before_request_only"] is True


# ---- the second round (first real runs: Orencia UHC, Xolair Blue Shield) ---------------------------------------------
@needs_matcher
def test_high_dose_steroid_is_a_confirm_item_quoting_the_vocab_source_and_stays_automatic(sorter):
    d = "Asthma symptoms remain uncontrolled despite 3 months of a high-dose inhaled corticosteroid with a LABA"
    row = sort_one(sorter, crit("step_therapy", d, regimens=[["high-dose inhaled corticosteroid", "long-acting beta agonist (LABA)"]],
                                min_duration_months=3, high_dose=True), "Moderate to severe persistent allergic asthma")
    assert row["params"]["at_max_dose"] is True and "wording_flags" not in row["params"]
    assert any(r.startswith(typed_sort.CONFIRM) and "GINA" in r for r in row["review_reasons"]), row["review_reasons"]


@needs_matcher
def test_high_dose_of_a_drug_with_no_dose_table_goes_to_manual_review(sorter):
    row = sort_one(sorter, crit("step_therapy", "Trial of methotrexate at a high-dose", drugs_any_of=["methotrexate"], high_dose=True))
    assert row["params"]["wording_flags"] and "methotrexate" in row["review_reasons"][0]


def test_high_dose_is_not_the_maximum_dose_in_the_contract():
    d = "Used a high-dose inhaled corticosteroid"
    assert [k for k, _ in contract.sentence_problems(crit("step_therapy", d, drugs_any_of=["inhaled corticosteroid"]))] == ["dose_word_not_in_fields"]
    assert not contract.sentence_problems(crit("step_therapy", d, drugs_any_of=["inhaled corticosteroid"], high_dose=True))
    assert [k for k, _ in contract.sentence_problems(crit("step_therapy", d, drugs_any_of=["inhaled corticosteroid"], at_max_dose=True))] == ["dose_field_mismatch"]
    mx = "Trial at the maximally indicated dose"
    assert [k for k, _ in contract.sentence_problems(crit("step_therapy", mx, drugs_any_of=["x"]))] == ["dose_word_not_in_fields"]
    assert not contract.sentence_problems(crit("step_therapy", mx, drugs_any_of=["x"], at_max_dose=True))


@needs_matcher
def test_the_source_tag_quoted_to_the_reviewer_is_the_one_the_matcher_quotes(sorter):
    sys.path.insert(0, str(MATCHER))
    from matcher import checks
    sc, V = sorter
    for text in ("high-dose inhaled corticosteroid", "maximally dosed inhaled steroid", "medium- or high-dose inhaled corticosteroid",
                 "inhaled steroid (fluticasone > 440 mcg daily)"):
        ctx = {"leaf_text": text.lower(), "vocab": V}
        assert checks._ics_threshold(ctx)[1] == typed_sort.ics_source_tag(text), text


@needs_matcher
def test_a_response_with_no_score_named_in_the_policy_uses_the_cited_default_and_asks_for_confirmation(sorter):
    sent = "Asthma symptoms have improved while on Xolair"
    vague = sort_one(sorter, crit("positive_clinical_response", sent, measures=["Asthma symptoms"]), "Moderate to severe persistent allergic asthma")
    assert "wording_flags" not in vague["params"] and vague["params"]["measures"] == ["ACT"]            # still checked automatically
    assert vague["needs_review"] and vague["review_reasons"][0].startswith(typed_sort.CONFIRM) and "Schatz" in vague["review_reasons"][0]
    ra = sort_one(sorter, crit("positive_clinical_response", "Documentation of positive clinical response"))   # CDAI's vocab 'why' is an internal script, not a source
    assert ra["params"]["wording_flags"] and not any(r.startswith(typed_sort.CONFIRM) for r in ra["review_reasons"])
    assert typed_sort.cited_rule({"why": "Schatz 2009, J Allergy Clin Immunol"}) and not typed_sort.cited_rule({"why": "same as summarize_ra_output.py (CDAI <= 22)"})
    human = sort_one(sorter, crit("positive_clinical_response", "Response as the prescriber decides", needs_human="left to the prescriber"), "Moderate to severe persistent allergic asthma")
    assert human["params"]["wording_flags"]                                                               # the model's own manual-review flag still wins
    named = sort_one(sorter, crit("positive_clinical_response", "Improvement in the Asthma Control Test (ACT) score", measures=["ACT"]),
                     "Moderate to severe persistent allergic asthma")
    assert "wording_flags" not in named["params"] and named["params"]["measures"] == ["ACT"]


@needs_matcher
def test_pre_treatment_lab_timing_is_accepted_and_read_as_before_the_request(sorter):
    c = crit("screening_or_lab", "Total serum IgE at least 30 IU/mL before treatment", lab_test="IgE", value_min=30, unit="IU/mL", timing="pre-treatment")
    assert contract.problems(c) == []
    assert sort_one(sorter, c, "Moderate to severe persistent allergic asthma")["params"]["timing"] == "baseline_before_as_of"


@needs_matcher
def test_a_typed_window_replaces_the_stale_no_time_window_note(sorter):
    row = sort_one(sorter, crit("event_count", "One or more acute asthma-related ED visit(s)", event="acute asthma-related ED visit", min_count=1, lookback_months=12),
                   "Moderate to severe persistent allergic asthma")
    assert row["params"]["lookback_days"] == 365 and not any("no time window" in n for n in row["notes"])


def test_one_alternative_of_an_and_or_sentence_is_a_reworded_note_not_an_invented_error():
    from phase1 import verifier
    section = verifier.norm("Asthma symptoms have improved and/or controlled while on Xolair. Dose does not exceed the FDA-approved maximum")
    assert verifier._recombined("Asthma symptoms controlled while on Xolair", section)
    assert verifier._recombined("Asthma symptoms have improved while on Xolair", section)
    assert not verifier._recombined("Patient has had two hospital admissions for asthma", section)      # a word the PDF lacks: still an error
    assert not verifier._recombined("Dose controlled", section)                                           # too short to prove anything


def test_prompts_teach_the_dose_and_response_rules():
    built = prompts.build_criteria_prompt({}, None)
    assert "high_dose" in built and "is NOT the maximum dose" in built and "no score named in the PDF" in built and "confirm it" in built and "FDA-approved" in built
    assert "high_dose" in reviewer.REVIEW_SYSTEM and "never at_max_dose" in reviewer.REVIEW_SYSTEM
