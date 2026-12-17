# PA Assistant: web UI (Maria, Days 1 and 2)

The website for the Kaavish I demo. Runs today on sample data; switches to the real backend with one setting.

## Run it

Needs Node.js 20.9 or newer (Maria has 24).

```
npm install
npm run dev
```

Open http://localhost:3000. Click one of the three demo accounts on the login page (password `demo123`).

Roles follow the SDS (section 4.5 table, section 8 navigation).

| Account | Role | Lands on | Can do |
|---|---|---|---|
| Ayesha Khan (`ayesha`) | Clinic staff | Dashboard | Patients, Import patient, Evaluate, results; read rule records |
| Daniyal Mirza (`daniyal`) | KB reviewer | Review queue | Review flagged criteria (approve / correct / reject), open records and their PDFs, approve records, upload a policy |
| Zara Siddiqui (`zara`) | Admin | Users | Create, deactivate and change roles of accounts; audit log with chain check |

In sample mode, everything you do (evaluations, imports, review decisions, approvals, new users, audit rows) is kept in this browser only. "reset demo data" under the accounts clears it, so the demo starts fresh. You stay logged in until you log out.

## Switching to the real backend (Day 3)

1. Copy `.env.example` to `.env.local` and set `NEXT_PUBLIC_API_URL=http://localhost:8000`.
2. Restart `npm run dev`. The yellow "Sample data" tag disappears. No screen code changes.
3. Run `npm run check:api -- http://localhost:8000`. It logs in as each role, calls every route the screens use, and checks each answer against the contract. Fix anything marked ✗.

Every backend call lives in one file, `src/lib/api.ts`. Routes and shapes: `contracts/api.md`.

## Commands

| Command | What it does |
|---|---|
| `npm run dev` | Start the site |
| `npm run build` | Production build (also type-checks) |
| `npm run check:mock` | Checks the sample data still matches the contract |
| `npm run check:api -- <url>` | Checks the real backend matches the contract (never calls the PDF upload, so no OpenAI credits) |
| `npm run mock:data` | Rebuilds all sample data from `../sakina_matcher` and the FYP repo cloned next to this folder (Python 3.9+) |

## Where things are

| Path | What |
|---|---|
| `src/app/login` | Login page |
| `src/app/home` | Dashboard, one per role |
| `src/app/patients` | Patient list with search and disease filter |
| `src/app/evaluations/[id]` | Evaluation result: headline, criteria tree, evidence, to-do list |
| `src/app/review`, `src/app/review/[id]` | KB review queue and review detail (criterion beside the policy PDF) |
| `src/app/rule-records`, `src/app/rule-records/[id]` | Rule record list and viewer (section, page, Open PDF, Approve) |
| `src/app/upload` | Policy PDF upload with progress (the only screen that spends OpenAI credits, on click) |
| `src/app/users`, `src/app/audit` | Admin: user accounts; audit log with chain check |
| `src/components/ImportPatient.tsx`, `src/lib/fhirImport.ts` | Import patient. In sample mode the file is read in the browser with the same rules the backend should use |
| `public/mock/`, `public/policies/` | Record details, review items and payer PDFs for sample mode |
| `src/lib/api.ts` | The only file that talks to the backend (sample or real) |
| `src/lib/labels.ts` | The five SDS labels: colour, icon, meaning; headline wording |
| `src/app/globals.css` | Colour palette, change once and every screen follows |
| `src/mock/` | Sample data. Criteria text and tree shapes are real (from Sakina's sorted records); patients and results are made up |
| `scripts/contract.mjs` | The contract written as checks, shared by `check:mock` and `check:api` |
| `contracts/api.md` | API routes draft (C5) for Yusra |

## The six sample patients

| Patient | Request | Shows |
|---|---|---|
| Layla Hartmann | Cimzia, UHC | Ready once the doctor signs (already checked) |
| Omar Whitfield | Cimzia, UHC | Planted failure: DMARD trial too short → Not Met |
| Grace Okafor | Cimzia, UHC | Dose in a unit we can't read → Unclear |
| Noah Delgado | Xolair, Cigna | Meets every requirement (already checked) |
| Priya Nair | Xolair, Cigna | Planted failure: IgE too low → Not Met |
| Ethan Brooks | Xolair, Cigna | No recent lung function test → Missing |

Import Brunilda's file (or any Synthea patient) on the Patients page to try Import. Sample mode can't evaluate imported patients (there's no matcher in the browser); that works once the backend is connected.

Not Applicable never appears: none of the demo criteria have a "does not apply when" condition. The screens support it.
