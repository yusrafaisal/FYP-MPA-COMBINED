# API routes (plan's contract C5), DRAFT v0.2

**Status:** draft. Route names agreed by Yusra on 9 Dec ("fine for now"). Roles follow the SDS (section 4.5 table, section 8 navigation), confirmed 9 Dec.
Yusra owns this file. Change anything, but tell Maria, because `src/lib/api.ts` follows it.

**What it is.** The list of addresses the website calls on the backend (FastAPI), what it sends, and what comes back.
The UI runs on sample data until the backend is up. Setting `NEXT_PUBLIC_API_URL` switches it to the real backend; no screen changes.

**v0.2 changes:** roles now match the SDS (admin no longer sees patients or records); added `POST /patients/import`, review items, record PDF, users. `PatientSummary.record_id` may be `null`.

## General rules

- Base URL: `http://localhost:8000` in development. All bodies are JSON unless noted.
- Login uses a server-side session cookie. SDS: ends after 15 minutes without activity. Make the minutes a setting (e.g. `SESSION_TIMEOUT_MINUTES`): very large while developing (Yusra's request), 15 for the demo.
- The UI sends `credentials: "include"` on every call, so the backend needs CORS with `allow_credentials=True` and the UI's origin (`http://localhost:3000`).
- No session → `401`. Wrong role → `403`, refused before any data is read (SDS 4.5).
- Errors always look like `{"error": {"code": "NOT_FOUND", "message": "plain sentence"}}`.
- Dates are `YYYY-MM-DD`; timestamps are ISO 8601 in UTC (`2026-12-09T10:15:00Z`).
- Every call that changes something, and every read of patient data, writes one audit row (SDS 4.5).

## Roles (SDS 4.5 and 8)

| Role value | Shown as | Lands on | Can use |
|---|---|---|---|
| `clinic_staff` | Clinic staff | Dashboard `/home` | patients, import, evaluations; rule records read only |
| `kb_reviewer` | KB reviewer | Review queue `/review` | rule records, review items, approve, policy upload |
| `admin` | Admin | Users `/users` | user accounts; audit log (the SDS names no role for the audit log; given to admin) |

## Routes

| Method and path | Who | Sends | Returns |
|---|---|---|---|
| `POST /auth/login` | anyone | `{"username", "password"}` | `200 {"user": User}` and sets the cookie; `401` if wrong or deactivated |
| `POST /auth/logout` | logged in | nothing | `204` |
| `GET /me` | logged in | nothing | `200 User` or `401` |
| `GET /patients` | clinic_staff | optional `?disease=ra|asthma|ad&q=text` | `200 {"items": [PatientSummary]}` |
| `GET /patients/{patient_id}` | clinic_staff | nothing | `200 PatientSummary` |
| `POST /patients/import` | clinic_staff | multipart: `file` (one FHIR bundle .json) | `201 ImportResult`; `400` if the file can't be read (message says why) |
| `POST /evaluations` | clinic_staff | `{"patient_id", "record_id"?, "therapy_phase"?}` (record defaults to the patient's, phase to `initial`) | `201 Evaluation` (C4, Sakina's `evaluation.example.json`); `409` if the patient has no policy on file |
| `GET /evaluations?patient_id=` | clinic_staff | nothing | `200 {"items": [EvaluationSummary]}`, newest first |
| `GET /evaluations/{evaluation_id}` | clinic_staff | nothing | `200 Evaluation` (C4) |
| `GET /rule-records` | kb_reviewer, clinic_staff (read) | optional `?status=draft|active` | `200 {"items": [RuleRecordSummary]}` |
| `GET /rule-records/{record_id}` | kb_reviewer, clinic_staff (read) | nothing | `200 RuleRecordDetail` |
| `GET /rule-records/{record_id}/pdf` | kb_reviewer, clinic_staff | nothing | `200` the payer PDF (`application/pdf`, `Content-Disposition: inline`). The UI adds `#page=N` |
| `POST /rule-records/{record_id}/approve` | kb_reviewer | `{"note"?}` | `200 {"record_id", "status": "active", "approved_by", "approved_at"}`; `409 OPEN_REVIEW_ITEMS` while any review item of the record is open |
| `GET /review-items` | kb_reviewer | optional `?record_id=&status=open|decided` | `200 {"items": [ReviewItem]}` |
| `GET /review-items/{item_id}` | kb_reviewer | nothing | `200 ReviewItem` |
| `POST /review-items/{item_id}/decision` | kb_reviewer | `{"decision": "approve"|"correct"|"reject", "corrected_check"?, "note"}` | `200 ReviewItem` (now `decided`). `note` required for correct and reject; `corrected_check` required for correct. Deciding again replaces the earlier decision |
| `POST /policies` | kb_reviewer | multipart: `file` (PDF), `payer`, `drug` | `202 {"run_id"}` |
| `GET /runs/{run_id}` | kb_reviewer | nothing | `200 Run`. The UI polls every 2 seconds until `done` or `failed` |
| `GET /users` | admin | nothing | `200 {"items": [AdminUser]}` |
| `POST /users` | admin | `{"username", "display_name", "role", "password"}` | `201 AdminUser`; `409` if the username is taken |
| `PATCH /users/{id}` | admin | `{"role"?, "is_active"?}` | `200 AdminUser`; `400` if admins change themselves |
| `GET /audit?limit=200` | admin | nothing | `200 {"items": [AuditRow]}`, newest first |
| `GET /audit/verify` | admin | nothing | `200 {"ok": true, "checked": 128, "first_bad_id": null}` |

## PA requests (added Dec 2026)

Admin (Zara) generates a request for one patient, one drug and one insurer; clinic staff (Ayesha) check the chart; the KB reviewer (Daniyal) sees which policies are still missing. Whether a rule record exists is worked out on every read: it must be **active, in use, and uploaded in the app (source `upload` or `review`)**. Records from the `normalized` folder (source `repo`) never count.

| Method and path | Who | Sends | Returns |
|---|---|---|---|
| `GET /pa-requests/options` | admin | nothing | `200 {"drugs": [string], "payers": [string]}` |
| `GET /pa-requests/patients` | admin | nothing | `200 {"items": [RequestPatient]}` (no chart results) |
| `POST /pa-requests` | admin | `{"patient_id", "drug", "payer"}` | `201 PaRequest`; `409 DUPLICATE_REQUEST`; `400 BAD_PAYER` / `BAD_DRUG` |
| `GET /pa-requests` | clinic_staff | nothing | `200 {"items": [PaRequest]}`, newest first |
| `POST /pa-requests/{id}/check` | clinic_staff | nothing | `201 Evaluation` (same as `POST /evaluations`); `409 NO_RECORD` while no active rule record exists |
| `GET /pa-requests/needed` | kb_reviewer | nothing | `200 {"items": [{drug, payer, count, since}]}` requests with no rule record, grouped by drug + payer |

```text
PaRequest      { request_id, patient: {patient_id, display_name, age, sex, disease, icd10}, drug, payer, created_at, created_by,
                 record_id,                       # the active rule record the check will use; null = none yet
                 state,                           # no_record | waiting | checked
                 last_evaluation: EvaluationSummary | null }
RequestPatient { patient_id, display_name, sex, birth_date, age, disease, icd10, requested_drug, payer, plan_type, request_date,
                 requests: [{request_id, drug, payer, state}] }          # open requests only
```

## Conversational Correct (added Dec 2026)

The Correct button on a review item opens a chat. The reviewer says what is wrong; the AI (Yusra's fixer) either asks a
question or proposes a fix. Nothing is saved on the record until the reviewer presses Apply. Each message is a real AI call
(`LLM_MODE=openai`, same model, prices and `MAX_SPEND_USD` cap as an upload; 409 `CHAT_OFF` otherwise, 409 `AI_BUSY` while an
upload or another chat message is running). The conversation is saved in the new `review_chat` table and each message and
each Apply is written to the audit log.

| Route | Who | |
|---|---|---|
| `GET /review-items/{id}/chat` | kb_reviewer | `{ messages: ChatMessage[] }` |
| `POST /review-items/{id}/chat` `{ text }` | kb_reviewer | the reviewer's message and the AI's answer; returns `{ messages }` |
| `POST /review-items/{id}/chat/apply` `{ message_id }` | kb_reviewer | saves the proposal as this item's Correct decision (`corrected_check` + `corrected_params`); returns `{ item, messages }`; 409 `STALE_PROPOSAL` if it is not the latest open proposal |

```
ChatMessage { id, role: "user" | "assistant", author, text, at,
              proposal: null | { before: {check, params, plain}, after: {check, params, plain}, note,
                                 state: "open" | "applied" | "superseded", can_apply, cost_usd } }
```

The reviewer is the authority: a value the policy text does not contain is applied, not refused. The proposal then has
`override: true`, and Apply saves the note as "Reviewer decision, not stated in the policy: ...". The AI asks at most one short
question and never repeats it. A fix that would change any other line is refused. Approval is unchanged: `make_version` applies the saved `corrected_check` / `corrected_params`.

## Shapes

```text
User              { id, username, display_name, role }
AdminUser         User + { is_active, created_at }

PatientSummary    { patient_id, display_name, sex, birth_date, age,      # age on the request date
                    disease, icd10, requested_drug, payer, plan_type,     # disease: ra | asthma | ad
                    record_id,                                            # null = no policy on file
                    request_date,                                         # = as_of
                    last_evaluation: EvaluationSummary | null }

ImportResult      { patient: PatientSummary, notes: [string] }            # notes = plain sentences: what was read, what was missing

EvaluationSummary { evaluation_id, created_at, root_result,
                    root_result_if_attested, decision }                  # same names as C4

RuleRecordSummary { record_id, drug, payer, plan_type, status,           # status: draft | active
                    diseases, indication_count, criteria_count,
                    needs_review_count, has_patients }

RuleRecordDetail  { record_id, drug, requested_ingredient, payer, plan_type, status, approved_by?, approved_at?,
                    policy: { policy_number, effective_date, retrieved_date, document_sha256 },
                    pdf_url, review_note,
                    indications: [{ indication_id, indication_name, disease, icd10_codes,
                                    criteria_sets: [{ tier, therapy_phase, in_scope, root: Group }] }] }
  Group           { node_type: "group", operator: ALL|ANY, label, children: [Group | Criterion] }
  Criterion       { node_type: "criterion", key, criterion_id, text, check, params, notes,
                    needs_review, review_reasons, criticality,
                    source: { section, page, policy } }                   # from the original record; no quote text exists

ReviewItem        { item_id, record_id, drug, payer, key, criterion_id, text, check, params, notes,
                    reasons, in_scope, indication_name, tier, phase, source, pdf_url,
                    status: open | decided,
                    decision: null | { decision, corrected_check, note, reviewer, decided_at } }

Run               { run_id, status, progress, step, record_id, error }   # status: queued | running | done | failed
AuditRow          { id, at, actor, role, action, target, hash, prev_hash }
```

**Where review items come from:** every criterion that Sakina's sorting script marked `needs_review`, with her `review_reasons` (182 today). **Where `source` comes from:** the `source` block of the original rule record (section, page, policy). 668 of 1,063 criteria have a page.

## How the import picks the policy (agreed with Yusra, 9 Dec)

1. **Requested drug:** the newest `MedicationRequest` whose medicine name contains a name of a drug we hold a policy for. Names come from Sakina's `vocab.json` (brand and generic). Nothing is hard-coded to one disease.
2. **Insurer:** from the insurance claim records (`ExplanationOfBenefit.insurer.display`, else the claim's own `Coverage`). Use the claim closest to the request date. Map to the record id with `vocab.json` `payers`, and the plan from the words commercial / medicare / medicaid / medi-cal.
3. **Diagnosis:** first ICD-10 code on the problem list that matches RA (M05, M06), asthma (J45) or atopic dermatitis (L20). None → `400`.
4. **Policy:** the rule record with that drug, payer and plan. None → the patient is still imported with `record_id: null`, and the UI shows "No policy on file".

The UI's sample mode does the same steps in the browser (`src/lib/fhirImport.ts`), so the backend can copy the logic.

## API credits (OpenAI)

Only `POST /policies` spends credits. The UI calls it only when a KB reviewer clicks **Upload and extract**, never on page load. Evaluations, import and review are plain code. `npm run check:api` never calls `/policies`.

## Backend checklist so Day 3 is plug-in

1. Seed three demo users: `ayesha` (clinic_staff), `daniyal` (kb_reviewer), `zara` (admin). `check:api` reads the password from `DEMO_PASSWORD`, default `demo123`.
2. CORS: `allow_origins=["http://localhost:3000"]`, `allow_credentials=True`.
3. Session cookie: `HttpOnly`, `SameSite=Lax`, no `Secure` flag on localhost (ports 3000 and 8000 are the same site).
4. Run `npm run check:api -- http://localhost:8000` from the UI folder: every line should be ✓. It also checks that each role is refused where the SDS says so.
5. The evaluation body is Sakina's C4 file as the matcher returns it, unchanged.
