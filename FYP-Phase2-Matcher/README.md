# Sakina: chart matcher, Day 1 output (9 Dec 2026)

Keep this folder locally; push it to the FYP repo later. Plan folder names are kept (`normalized/`, `contracts/`, `scripts/`).

## What is here

| Path | What it is |
|---|---|
| `scripts/sort_criteria.py` | Reads every rule record and sorts each criterion into one of 13 check types, with its details. No AI, no internet, no installs |
| `vocab/vocab.json` | Lookup lists: drug names and brands, drug groups (e.g. "DMARDs"), specialist codes, lab codes. Edit this, rerun, no code change |
| `normalized/manual_fixes.json` | Hand fixes for criteria the script can't read correctly. Reapplied on every run |
| `normalized/<record>.json` | Output: one sorted record per rule record (18 files) |
| `normalized/review_report.csv` | Every criterion, its check type, and whether a person should look at it |
| `contracts/sorted_record_format.md` + example | The sorted record format (plan's C3) |
| `contracts/evaluation_format.md` + example | The result format the matcher will return and Maria's UI shows (plan's C4) |

## How to run

Needs Python 3.9 or newer. Nothing to install.

```
cd sakina_matcher
python scripts/sort_criteria.py --repo "C:\path\to\FYP-phase-1--Rule-Records-Generation"
```

It prints one line per record and the number of criteria still needing review. Rerun it whenever a rule record or `vocab.json` changes.

## Result today

- 894 criteria sorted across 18 record files. 224 of them are in the RA and asthma criteria sets that our Synthea patients are scored on.
- I read all 224 and checked the script's output. 9 are flagged as "Missing, not in chart": things our charts never record (exercise challenge, bronchial challenge, worsening on steroid taper, "already on Xolair under a UHC approval", and 4 "chronic / dependent on oral steroids" lines). All 9 sit inside an "any of" group, so they can't fail a patient on their own.
- The other 670 criteria (Crohn's, psoriasis, urticaria and so on) are sorted by the script but not hand-checked, because no patient uses them yet.
- No API credits used. Later, an optional AI check can be run on the flagged criteria only.

## Two more decisions

- **Attestations.** They are never in a chart, so by the strict SDS rule every patient would come out Missing and nobody would pass. The result format keeps the strict answer (`root_result`) and adds `root_result_if_attested`. Pass/fail for the accuracy score uses the second one, which matches how the answer keys were built.
- **"Currently on the drug" ignores the request itself.** The chart always holds the new Cimzia order, so without this rule every patient would pass the step-therapy line "patient is currently on Cimzia".

## Day 2: the matcher (9 Dec 2026)

| Path | What it is |
|---|---|
| `matcher/chart_reader_synthea.py` | Reads a Synthea patient file into simple lists (meds, labs, visits, doctors). The only file that knows FHIR. Swap it for Hamayel's converter later; format in `contracts/chart_format.md` |
| `matcher/checks.py` | The 13 check types, one function each |
| `matcher/engine.py` | Picks the drug request, insurer, rule record and criteria set; runs the checks; SDS roll-up; builds the result |
| `matcher/vocab.py` | Drug / lab / visit matching using `vocab/vocab.json` |
| `scripts/evaluate_patient.py` | Check one patient and print the result tree |
| `tests/test_matcher.py` | small made-up cases, one or more per check type, plus the roll-up rules |

Run one patient:
```
python scripts/evaluate_patient.py "PATH\Brunilda....json" --practitioners "PATH\folder_with_practitionerInformation_files"
python scripts/evaluate_patient.py "PATH\Anna....json" --practitioners "PATH\folder" --phase continuation
```
Run the tests: `python -m unittest discover tests -v` 

How it picks things (nothing is per patient or per disease):
- Request = the earliest active order of any drug that has a rule record. First request is judged on its date; renewal on the last follow-up visit.
- Insurer = the insurance on the request date. Record = that drug + that insurer.
- Criteria set = the indication whose diagnosis codes the patient has; "medically necessary" tier when there is one.
- "Active on the request date" = ordered by then and still active in the file (Synthea has no stop dates; same as the answer keys).

Checked against the answer keys by hand: Brunilda (Cimzia UHC) first request PASS, renewal FAIL (CDAI 36.2 to 35.2, still above 22). Anna (Xolair Cigna) first request PASS, renewal PASS. All four agree with the answer-key rules.

## Day 3 ()

`scripts/run_matcher.py` over every patient file, writes `matcher_results.csv`, then `score_matching.py` for the accuracy numbers.

How to run it once you have the patient zip (from the sakina_matcher folder):

Unzip the patients into a folder. Keep the practitionerInformation files in that same folder.
python scripts/run_matcher.py PATIENT_FOLDER --out matcher_results.csv
This checks every patient twice (first request and renewal) and writes the results spreadsheet.
Make the answer keys with Hamayel's scripts from FYP_Synthea_Code/3_answer_keys:
python summarize_ra_output.py PATIENT_FOLDER
python summarize_asthma_output.py PATIENT_FOLDER
Score it: python score_matching.py matcher_results.csv ra_patient_summary.csv asthma_patient_summary.csv

Test result: on Brunilda and Anna, all 4 results matched the answer key. Brunilda's renewal correctly fails on "no positive response". Two patients is too few to quote as accuracy, so the slide numbers need the full patient set.

Optional: add --json-dir results_json in step 2 to also save one full result file per patient (useful for Maria's screens).