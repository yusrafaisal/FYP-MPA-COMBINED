# Format: evaluation result (plan's contract C4)

**What it is.** What the matcher returns when one patient is checked against one rule record. Maria's screens show it, and Yusra's API stores it and returns it from `/evaluations`.

**Example:** `evaluation.example.json` (made-up RA patient, Cimzia + UHC, initial request).

## Top level

| Field | Meaning |
|---|---|
| `evaluation_id` | UUID |
| `created_at`, `matcher_version` | When and with which matcher version |
| `patient_id`, `patient_file` | Which patient |
| `record_id`, `record_status`, `sorted_record_sha256` | Which rule record, its status (draft/active), and a fingerprint of the exact file used, so a result can be reproduced |
| `indication_id`, `tier`, `therapy_phase` | Which criteria set was used |
| `as_of`, `as_of_source` | The date the chart is judged on: the date of the drug request (plan decision 5) |
| `root_result` | Overall result by the SDS rules: Met, Not Met, Missing, Unclear or Not Applicable |
| `root_result_if_attested` | Same, but counting prescriber attestations as given |
| `decision` | `pass` if `root_result_if_attested` is Met, else `fail`. This is what the accuracy score uses |
| `counts` | Number of criteria with each result |
| `tree` | The criteria tree with a `result` on every group and criterion |
| `outstanding` | Every criterion that is Not Met, Missing or Unclear and still blocks the result, with what is needed (SDS step 7). Options inside an "any one of" group that is already Met are left out, since nothing is needed for them |

**Why two overall results.** Almost every policy has an attestation line ("prescriber attests the patient cannot self-inject"). It can never be in a chart, so by the strict SDS rules the overall result would be Missing for every patient and nobody would ever pass. `root_result` keeps the strict answer for the screen. `root_result_if_attested` answers "is the chart ready once the doctor signs?", which is how the answer keys were built.

## Each criterion in the tree

| Field | Meaning |
|---|---|
| `key`, `criterion_id`, `text`, `check` | From the sorted record |
| `result` | One of the five SDS labels, spelled exactly: `Met`, `Not Met`, `Missing`, `Unclear`, `Not Applicable` |
| `reason_code` | Why, from the list below |
| `reason_text` | One plain sentence for the screen |
| `evidence` | Chart items used: `resource_type`, `resource_id`, `path`, `date`, `display`, `value`, `unit`. Every Met has at least one item, except a Met that proves something is absent |

Groups carry `operator`, `label`, `result` and `children`.

## Reason codes

| Code | Result | Meaning |
|---|---|---|
| `VALUE_OK` | Met | Chart data satisfies the criterion |
| `ABSENT_CONFIRMED` | Met | Chart has entries of that kind and none are forbidden ones |
| `VALUE_FAILS` | Not Met | Chart data clearly fails |
| `NO_DATA` | Missing | Nothing usable in the chart |
| `OUTSIDE_WINDOW` | Missing | Data exists but outside the time window |
| `ATTESTATION_REQUIRED` | Missing | Needs a clinician's statement, never in a chart |
| `NOT_IN_STRUCTURED_DATA` | Missing | The kind of data our charts don't record (e.g. exercise challenge test) |
| `CONFLICTING_DATA` | Unclear | Two items on the latest date disagree |
| `UNIT_MISMATCH` | Unclear | Unit can't be converted |
| `INSUFFICIENT_DETAIL` | Unclear | e.g. a start or end date is missing for a duration |
| `CODE_PARTIAL_MATCH` | Unclear | Matched by text only, not by code |
| `APPLIES_WHEN_FALSE` | Not Applicable | Doesn't apply to this patient |

Roll-up follows SDS 4.3 exactly: Missing and Unclear never turn into Not Met.
