# PA Assistant backend (FastAPI)

Connects Maria's UI to Phase 1 (Yusra) and the matcher (Sakina). Routes and shapes: `contracts/api.md` in the UI repo.

## Folder layout

```
C:\fyp\
  FYP-Backend\                             this project
  FYP-phase-1--Rule-Records-Generation\    Yusra's repo
  FYP-Phase2-Matcher\                      Sakina's repo
  pa-assistant-ui\                         Maria's UI
  patients\                                Synthea patient files (not in git)
```

Other places can be set in a `.env` file (see `.env.example`).

## Run (Windows PowerShell)

```
cd C:\fyp\FYP-Backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Check it: open http://localhost:8000/health (all folders `found: true`) and http://localhost:8000/docs (every route).

The database is the file `pa_assistant.db` in this folder. Delete it to start fresh; it is rebuilt on the next start.

## Progress

- [x] Step 1: skeleton (settings, tables, error format, CORS)
- [x] Step 2: login, roles, users, audit log
- [x] Step 3: load rule records and review items
- [x] Step 4: rule record and review routes
- [x] Step 5: load patients, patient routes, import one file
- [x] Step 6: evaluations (run, list, open one)
- [x] Step 7: compare with the answer-key CSVs (`python -m scripts.parity`)
- [x] Step 8: policy upload (`POST /policies`, `GET /runs/{id}`), record versions, approval switches versions

## Where the rule records come from

On every start the backend reads Sakina's `normalized/*.json` (the sorted records) and Yusra's original records, and
loads them with their review items. A record whose sorted file changed is refreshed; approvals and review decisions are
kept. So after `git pull` in either repo, just restart the backend.

**Patients.** On every start the backend reads the chart files in `C:\fyp\patients` (all subfolders) with Sakina's chart
reader. A chart becomes a patient only if it has an order for a drug we hold a policy for; the rest are background
patients and are skipped. The first start reads every file and takes a few minutes; after that only new or changed files
are read (the `chart_files` table remembers what was checked). To read everything again, stop the backend and delete
`pa_assistant.db` (this also clears approvals and review decisions).

**Policy upload (step 8).** A KB reviewer uploads a payer PDF on Maria's Upload page. The backend runs Yusra's Phase 1
(`coordinator.draft`), sorts the result with Sakina's sorter (`app/services/sorting.py`) and saves it as a new DRAFT
version (for example `orencia__uhc__commercial__v2`). Sakina's sorter flags, Yusra's leftover errors/warnings and any
`select_by` fork become review items. Patient checks keep using the current version until the reviewer approves the new
one; approving moves the patients over. Old versions and old results are kept. `scripts.parity` always tests the repo
versions. Set the mode in `.env` (see `.env.example`):

- `LLM_MODE=off` (default): uploads are refused, nothing can spend credits.
- `LLM_MODE=replay`: free. Yusra's real code runs on the real PDF; each AI answer comes from the finished record for that
  drug + payer. Use it to test the whole flow.
- `LLM_MODE=openai`: real credits. Also set `OPENAI_API_KEY`, `OPENAI_MODEL` and `MAX_SPEND_USD` (cap per upload).

