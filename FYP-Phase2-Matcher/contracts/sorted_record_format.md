# Format: sorted rule record (plan's contract C3)

**What it is.** The original rule record, with every criterion labelled with *what kind of check it is* and the *details the matcher needs*. One file per record: `normalized/<record_id>.json`. Made by `scripts/sort_criteria.py` (no AI), plus hand fixes from `normalized/manual_fixes.json`.

**Who uses it.** Sakina's matcher reads it. Yusra's loader stores it next to the original record in the database.

**Example:** `sorted_record.example.json` (Cimzia + UHC, rheumatoid arthritis, initial request).

## File layout

```
record_id, source_file, drug, requested_ingredient, payer, status
indications[]
  indication_id, indication_name, disease ("ra", "asthma" or null), icd10_codes
  criteria_sets[]
    tier, therapy_phase ("initial" / "continuation"), in_scope (true = RA/asthma set our patients use)
    root  -> a tree of groups and criteria
```

A **group** is `{"node_type": "group", "operator": "ALL" or "ANY", "label", "children": [...]}`. ALL = every child must pass, ANY = one is enough. The tree is copied unchanged from the original record.

A **criterion** (one requirement) has:

| Field | Meaning |
|---|---|
| `key` | Unique id: `indication|tier|phase|criterion_id` (criterion ids repeat between initial and renewal, so this is the safe id) |
| `criterion_id`, `text`, `original_type`, `chart_fact_key` | Copied from the original record |
| `check` | Which of the 13 check types runs (table below) |
| `params` | The details for that check |
| `applies_when` | `null` normally. `{"never": true}` = the line is not a requirement (e.g. a waiver), so the result is Not Applicable |
| `needs_review`, `review_reasons` | true when a person should look at it |
| `notes` | How the script read the text, in plain words |
| `filled_by` | `script` or `claude` (hand fix) |
| `in_scope` | true if it belongs to an RA/asthma set that our patients are scored on |

## The 13 check types

These are kinds of logic, not a limit on criteria. All 892 criteria get one.

| Check | Example criterion | Main params |
|---|---|---|
| `diagnosis` | "moderately to severely active RA" | `icd10_prefixes`, `snomed`, `severity_rule` (e.g. CDAI > 10) |
| `age` | "18 years or older" | `op` (gt/gte/lt/lte), `value` |
| `prescriber_specialty` | "prescribed by a rheumatologist" | `specialties`, `nucc` codes |
| `prior_therapy` | "3-month trial of a DMARD" | `drugs`, `products` (optional brand-only list), `min_count`, `min_days`, `at_max_dose`, `lookback_days`, `intolerance_counts` |
| `current_therapy` | "on methotrexate alongside the drug" | `drugs`, `min_days`, `before_request_only` |
| `no_concurrent_drug` | "not combined with another biologic" | `drugs` (forbidden), `allowed` |
| `lab_threshold` | "IgE ≥ 30 IU/mL" | `measure`, `loinc`, `op`, `value`, `value_max`, `unit`, `timing` |
| `event_count` | "2+ steroid bursts in the last year" | `events` (medication or encounter type), `min_count`, `lookback_days` |
| `procedure` | "positive skin prick test" | `procedure`, `snomed` |
| `dosing` | "dosed per FDA label" | `drug`, `rule` (one rule per drug), `max_dose_mg` |
| `response` | "positive clinical response" | `measures`, `loinc` (CDAI for RA, ACT for asthma) |
| `attestation` | "prescriber attests ..." | none. Always Missing with reason `ATTESTATION_REQUIRED` |
| `other` | "positive exercise challenge test" | none. Missing with reason `NOT_IN_STRUCTURED_DATA` until someone handles it |

Drugs are stored as ingredient names (e.g. `certolizumab`). `vocab/vocab.json` turns each into brand names and RxNorm codes, so the matcher can find "certolizumab pegol 200 MG/ML [Cimzia]" in a chart.

## Rules everyone can rely on

- `check` is always one of the 13 values above.
- A check of `other` or `attestation` can only give Missing or Not Applicable, never Not Met, so it can never wrongly fail a patient on its own.
- Hand fixes live in `manual_fixes.json` and are reapplied on every rerun. Never edit the output files by hand.
