// The only file that talks to the backend.
// No NEXT_PUBLIC_API_URL  -> sample data (works offline; changes are kept in this browser only).
// NEXT_PUBLIC_API_URL set -> the real FastAPI backend, same functions, same shapes.
// Routes and shapes: contracts/api.md (C5).

import type {
  AdminUser, AuditRow, Evaluation, EvaluationSummary, ImportResult, NeededPolicy, PaOptions, PaRequest, PatientSummary,
  RequestPatient, ReviewChatMessage, ReviewDecision, ReviewItem, Role, RuleRecordDetail, RuleRecordSummary, Run, User,
} from "./types";
import { PAYERS, checkPlain, payerChoice } from "./labels";
import { activeLatest } from "./records";
import patientsJson from "@/mock/patients.json";
import recordsJson from "@/mock/rule_records.json";
import e1 from "@/mock/evaluations/SYN-RA-0001.json";
import e2 from "@/mock/evaluations/SYN-RA-0002.json";
import e3 from "@/mock/evaluations/SYN-RA-0003.json";
import e4 from "@/mock/evaluations/SYN-AS-0001.json";
import e5 from "@/mock/evaluations/SYN-AS-0002.json";
import e6 from "@/mock/evaluations/SYN-AS-0003.json";

const BASE = process.env.NEXT_PUBLIC_API_URL;
export const USING_MOCK = !BASE;

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    credentials: "include",
    headers: init.body instanceof FormData ? init.headers : { "Content-Type": "application/json", ...init.headers },
  });
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new ApiError(res.status, body?.error?.code ?? "ERROR", body?.error?.message ?? res.statusText);
  }
  return body as T;
}

const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

// ================================================================== sample data

export const DEMO_USERS: (User & { password: string; blurb: string })[] = [
  { id: "u1", username: "ayesha", password: "demo123", display_name: "Ayesha Khan", role: "clinic_staff",
    blurb: "Checks patient charts before a request goes out" },
  { id: "u2", username: "daniyal", password: "demo123", display_name: "Daniyal Mirza", role: "kb_reviewer",
    blurb: "Reviews and approves payer rule records" },
  { id: "u3", username: "zara", password: "demo123", display_name: "Zara Siddiqui", role: "admin",
    blurb: "Manages user accounts and the audit trail" },
];

const MOCK_EVALS = [e1, e2, e3, e4, e5, e6] as unknown as Evaluation[];
const K = {
  session: "pa_mock_session", done: "pa_mock_evaluated", imported: "pa_mock_imported", decisions: "pa_mock_decisions", chat: "pa_mock_review_chat",
  approvals: "pa_mock_approvals", users: "pa_mock_users", audit: "pa_mock_audit", runs: "pa_mock_runs",
  requests: "pa_mock_requests",
};
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const now = () => new Date().toISOString();

function load<T>(key: string, fallback: T): T {
  if (typeof window === "undefined") return fallback;
  const raw = localStorage.getItem(key);
  return raw ? (JSON.parse(raw) as T) : fallback;
}
const save = (key: string, v: unknown) => localStorage.setItem(key, JSON.stringify(v));

function mockMe(): User {
  const u = load<User | null>(K.session, null);
  if (!u) throw new ApiError(401, "NOT_LOGGED_IN", "Please sign in.");
  return u;
}

/** Same roles as the real API (contracts/api.md), so a wrong-role call fails the same way. */
function mockAllow(...roles: Role[]): User {
  const u = mockMe();
  if (!roles.includes(u.role)) throw new ApiError(403, "FORBIDDEN", "Your role can't do this.");
  return u;
}

/** Sample audit trail: a seeded history plus every action done in this browser. */
type AuditEntry = Omit<AuditRow, "id" | "hash" | "prev_hash">;
const SEED_AUDIT: AuditEntry[] = [
  { at: "2026-12-09T06:31:44Z", actor: "zara", role: "admin", action: "user.create", target: "ayesha" },
  { at: "2026-12-09T06:50:02Z", actor: "daniyal", role: "kb_reviewer", action: "auth.login", target: "daniyal" },
  { at: "2026-12-09T06:51:27Z", actor: "daniyal", role: "kb_reviewer", action: "policy.upload", target: "cimzia_uhc.pdf" },
  { at: "2026-12-09T07:11:40Z", actor: "ayesha", role: "clinic_staff", action: "auth.login", target: "ayesha" },
  { at: "2026-12-09T07:15:02Z", actor: "ayesha", role: "clinic_staff", action: "evaluation.create", target: "SYN-RA-0001" },
];
/** Stand-in for SHA-256 in sample mode only; the backend uses real hashes. */
function fakeHash(s: string) {
  let h1 = 0x811c9dc5, h2 = 0x1b873593;
  for (const c of s) { h1 = Math.imul(h1 ^ c.charCodeAt(0), 16777619); h2 = Math.imul(h2 ^ c.charCodeAt(0), 2246822519); }
  return ((h1 >>> 0).toString(16).padStart(8, "0") + (h2 >>> 0).toString(16).padStart(8, "0")).repeat(4);
}
function auditRows(): AuditRow[] {
  const raw = [...SEED_AUDIT, ...load<AuditEntry[]>(K.audit, [])];
  let prev = "0".repeat(64);
  return raw.map((r, i) => {
    const hash = fakeHash(prev + JSON.stringify(r));
    const row = { ...r, id: i + 1, prev_hash: prev, hash };
    prev = hash;
    return row;
  });
}
function audit(action: string, target: string) {
  const u = load<User | null>(K.session, null);
  if (!u) return;
  save(K.audit, [...load<AuditEntry[]>(K.audit, []), { at: now(), actor: u.username, role: u.role, action, target }]);
}

function summarise(e: Evaluation): EvaluationSummary {
  const { evaluation_id, created_at, root_result, root_result_if_attested, decision } = e;
  return { evaluation_id, created_at, root_result, root_result_if_attested, decision };
}

async function fetchMock<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) throw new ApiError(404, "NOT_FOUND", "Not found.");
  return res.json();
}

function mergedItems(items: ReviewItem[]): ReviewItem[] {
  const d = load<Record<string, ReviewItem["decision"]>>(K.decisions, {});
  return items.map((it) => (d[it.item_id] ? { ...it, status: "decided" as const, decision: d[it.item_id] } : it));
}

function mergedRecords(): RuleRecordSummary[] {
  const a = load<Record<string, { by: string; at: string }>>(K.approvals, {});
  return (recordsJson as RuleRecordSummary[]).map((r) => (a[r.record_id] ? { ...r, status: "active" as const } : r));
}

// ---- PA requests, sample mode: kept in this browser only. A request has a rule record when an approved (active) record exists.
type StoredRequest = { request_id: string; patient_id: string; drug: string; payer: string; created_by: string; created_at: string };
const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
const mockPatients = () => [...load<PatientSummary[]>(K.imported, []), ...(patientsJson as PatientSummary[])];
function mockRecordFor(drug: string, payer: string): RuleRecordSummary | undefined {
  return activeLatest(mergedRecords()).find((r) => norm(r.drug) === norm(drug) && payerChoice(r.payer, r.plan_type) === payer);
}
function mockRequestOut(s: StoredRequest): PaRequest {
  const p = mockPatients().find((x) => x.patient_id === s.patient_id);
  const rec = mockRecordFor(s.drug, s.payer);
  const done = load<Record<string, EvaluationSummary>>(K.done, {})[s.patient_id];
  const last = rec && done && done.created_at >= s.created_at ? done : null;
  return {
    request_id: s.request_id,
    patient: { patient_id: s.patient_id, display_name: p?.display_name ?? s.patient_id, age: p?.age ?? null, sex: p?.sex ?? null,
      disease: p?.disease ?? null, icd10: p?.icd10 ?? null },
    drug: s.drug, payer: s.payer, created_at: s.created_at, created_by: s.created_by,
    record_id: rec?.record_id ?? null, state: last ? "checked" : rec ? "waiting" : "no_record", last_evaluation: last,
  };
}
const mockRequests = () => load<StoredRequest[]>(K.requests, []).map(mockRequestOut).sort((a, b) => b.created_at.localeCompare(a.created_at));

function staticUsers(): AdminUser[] {
  return DEMO_USERS.map((u) => ({ id: u.id, username: u.username, display_name: u.display_name, role: u.role,
    is_active: true, created_at: "2026-12-09T06:31:44Z" }));
}

// ================================================================== the API

export const api = {
  // ---------------------------------------------------------------- auth
  async login(username: string, password: string): Promise<User> {
    if (!USING_MOCK) return (await call<{ user: User }>("/auth/login", post({ username, password }))).user;
    await wait(400);
    const name = username.trim().toLowerCase();
    const u = DEMO_USERS.find((d) => d.username === name && d.password === password);
    const changed = load<AdminUser[]>(K.users, []).find((x) => x.username === name);
    if (changed && !changed.is_active) throw new ApiError(401, "INACTIVE", "This account has been deactivated.");
    if (!u) throw new ApiError(401, "BAD_LOGIN", "That username and password don't match.");
    const user: User = { id: u.id, username: u.username, display_name: u.display_name, role: changed?.role ?? u.role };
    save(K.session, user);
    audit("auth.login", user.username);
    return user;
  },

  async logout(): Promise<void> {
    if (!USING_MOCK) return call("/auth/logout", { method: "POST" });
    audit("auth.logout", load<User | null>(K.session, null)?.username ?? "");
    localStorage.removeItem(K.session);
  },

  async me(): Promise<User | null> {
    if (!USING_MOCK) {
      try { return await call<User>("/me"); } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    }
    return load<User | null>(K.session, null);
  },

  // ---------------------------------------------------------------- patients (clinic staff)
  async listPatients(): Promise<PatientSummary[]> {
    if (!USING_MOCK) return (await call<{ items: PatientSummary[] }>("/patients")).items;
    mockAllow("clinic_staff");
    await wait(200);
    const done = load<Record<string, EvaluationSummary>>(K.done, {});
    return [...load<PatientSummary[]>(K.imported, []), ...(patientsJson as PatientSummary[])].map((p) => ({
      ...p, last_evaluation: done[p.patient_id] ?? p.last_evaluation,
    }));
  },

  async getPatient(id: string): Promise<PatientSummary> {
    if (!USING_MOCK) return call<PatientSummary>(`/patients/${encodeURIComponent(id)}`);
    const p = (await api.listPatients()).find((x) => x.patient_id === id);
    if (!p) throw new ApiError(404, "NOT_FOUND", "No patient with that id.");
    return p;
  },

  /** Upload one FHIR bundle (.json). The backend reads drug, insurer and diagnosis and picks the policy. */
  async importPatient(file: File): Promise<ImportResult> {
    if (!USING_MOCK) {
      const fd = new FormData();
      fd.append("file", file);
      return call<ImportResult>("/patients/import", { method: "POST", body: fd });
    }
    mockAllow("clinic_staff");
    const { readBundle } = await import("./fhirImport");
    let json: unknown;
    try { json = JSON.parse(await file.text()); } catch { throw new ApiError(400, "BAD_FILE", "This file isn't valid JSON."); }
    let result: ImportResult;
    try { result = readBundle(json as Record<string, unknown>); } catch (e) {
      throw new ApiError(400, "BAD_FILE", e instanceof Error ? e.message : "Couldn't read this file.");
    }
    await wait(700);
    const list = load<PatientSummary[]>(K.imported, []).filter((p) => p.patient_id !== result.patient.patient_id);
    save(K.imported, [result.patient, ...list]);
    audit("patient.import", result.patient.patient_id);
    return result;
  },

  // ---------------------------------------------------------------- evaluations (clinic staff)
  async createEvaluation(patient_id: string): Promise<Evaluation> {
    if (!USING_MOCK) return call<Evaluation>("/evaluations", post({ patient_id }));
    mockAllow("clinic_staff");
    await wait(1400);
    const e = MOCK_EVALS.find((x) => x.patient_id === patient_id);
    if (!e) throw new ApiError(501, "NO_MATCHER", "Sample mode has no matcher. Imported patients are evaluated once the backend is connected.");
    const fresh = { ...e, created_at: now() };
    save(K.done, { ...load(K.done, {}), [patient_id]: summarise(fresh) });
    audit("evaluation.create", patient_id);
    return fresh;
  },

  async getEvaluation(id: string): Promise<Evaluation> {
    if (!USING_MOCK) return call<Evaluation>(`/evaluations/${encodeURIComponent(id)}`);
    mockAllow("clinic_staff");
    await wait(150);
    const e = MOCK_EVALS.find((x) => x.evaluation_id === id);
    if (!e) throw new ApiError(404, "NOT_FOUND", "No evaluation with that id.");
    const done = Object.values(load<Record<string, EvaluationSummary>>(K.done, {})).find((d) => d.evaluation_id === id);
    return done ? { ...e, created_at: done.created_at } : e;
  },

  // ---------------------------------------------------------------- rule records (KB reviewer; clinic staff read only)
  async listRuleRecords(): Promise<RuleRecordSummary[]> {
    if (!USING_MOCK) return (await call<{ items: RuleRecordSummary[] }>("/rule-records")).items;
    mockAllow("kb_reviewer", "clinic_staff");
    await wait(200);
    return mergedRecords();
  },

  async getRuleRecord(id: string): Promise<RuleRecordDetail> {
    if (!USING_MOCK) return call<RuleRecordDetail>(`/rule-records/${encodeURIComponent(id)}`);
    mockAllow("kb_reviewer", "clinic_staff");
    const d = await fetchMock<RuleRecordDetail>(`/mock/records/${encodeURIComponent(id)}.json`);
    const a = load<Record<string, { by: string; at: string }>>(K.approvals, {})[id];
    return a ? { ...d, status: "active", approved_by: a.by, approved_at: a.at } : d;
  },

  /** Where to open the payer PDF. Add #page=N to jump to a page. */
  policyPdfUrl(record_id: string, mockUrl: string | null): string | null {
    if (!USING_MOCK) return `${BASE}/rule-records/${encodeURIComponent(record_id)}/pdf`;
    return mockUrl;
  },

  /** Refused with 409 while the record still has open review items (decided with Yusra). */
  async approveRuleRecord(id: string, note = ""): Promise<{ record_id: string; status: "active"; approved_by: string; approved_at: string }> {
    if (!USING_MOCK) return call(`/rule-records/${encodeURIComponent(id)}/approve`, post({ note }));
    const u = mockAllow("kb_reviewer");
    const open = (await api.listReviewItems({ record_id: id })).filter((i) => i.status === "open").length;
    if (open) throw new ApiError(409, "OPEN_REVIEW_ITEMS", `${open} flagged item(s) still need a decision.`);
    await wait(500);
    const at = now();
    save(K.approvals, { ...load(K.approvals, {}), [id]: { by: u.username, at } });
    audit("rule_record.approve", id);
    return { record_id: id, status: "active", approved_by: u.username, approved_at: at };
  },

  // ---------------------------------------------------------------- review queue (KB reviewer)
  async listReviewItems(q: { record_id?: string; status?: "open" | "decided" } = {}): Promise<ReviewItem[]> {
    if (!USING_MOCK) {
      const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]).toString();
      return (await call<{ items: ReviewItem[] }>(`/review-items${qs ? `?${qs}` : ""}`)).items;
    }
    mockAllow("kb_reviewer");
    const all = mergedItems(await fetchMock<ReviewItem[]>("/mock/review_items.json"));
    return all.filter((i) => (!q.record_id || i.record_id === q.record_id) && (!q.status || i.status === q.status));
  },

  async getReviewItem(id: string): Promise<ReviewItem> {
    if (!USING_MOCK) return call<ReviewItem>(`/review-items/${encodeURIComponent(id)}`);
    const it = (await api.listReviewItems()).find((i) => i.item_id === id);
    if (!it) throw new ApiError(404, "NOT_FOUND", "No review item with that id.");
    return it;
  },

  async decideReviewItem(id: string, body: { decision: ReviewDecision; corrected_check?: string | null; corrected_details?: Record<string, unknown> | null; note: string }): Promise<ReviewItem> {
    if (!USING_MOCK) return call<ReviewItem>(`/review-items/${encodeURIComponent(id)}/decision`, post(body));
    const u = mockAllow("kb_reviewer");
    if (body.decision !== "approve" && !body.note.trim()) throw new ApiError(400, "NOTE_REQUIRED", "Add a short note saying why.");
    if (body.decision === "correct" && !body.corrected_check) throw new ApiError(400, "CHECK_REQUIRED", "Pick the corrected check type.");
    await wait(300);
    const decision = { decision: body.decision, corrected_check: body.corrected_check ?? null, note: body.note.trim(), reviewer: u.username, decided_at: now() };
    save(K.decisions, { ...load(K.decisions, {}), [id]: decision });
    audit(`review_item.${body.decision}`, id);
    return api.getReviewItem(id);
  },

  // ---------------------------------------------------------------- conversational Correct (KB reviewer): each message is a real AI call on the backend
  async getReviewChat(id: string): Promise<ReviewChatMessage[]> {
    if (!USING_MOCK) return (await call<{ messages: ReviewChatMessage[] }>(`/review-items/${encodeURIComponent(id)}/chat`)).messages;
    mockAllow("kb_reviewer");
    return load<Record<string, ReviewChatMessage[]>>(K.chat, {})[id] ?? [];
  },

  async sendReviewChat(id: string, text: string): Promise<ReviewChatMessage[]> {
    if (!USING_MOCK) return (await call<{ messages: ReviewChatMessage[] }>(`/review-items/${encodeURIComponent(id)}/chat`, post({ text }))).messages;
    // sample mode has no AI: the first message gets a question, later ones a pretend proposal, so the screen can be tried
    const u = mockAllow("kb_reviewer");
    await wait(700);
    const item = await api.getReviewItem(id);
    const all = load<Record<string, ReviewChatMessage[]>>(K.chat, {});
    const old = (all[id] ?? []).map((m) => (m.proposal?.state === "open" ? { ...m, proposal: { ...m.proposal, state: "superseded" as const, can_apply: false } } : m));
    const asked = old.some((m) => m.role === "assistant");
    const base = { author: "AI", at: now() };
    const mine: ReviewChatMessage = { id: old.length + 1, role: "user", author: u.username, text, at: now(), proposal: null };
    const plain = checkPlain(item.check);
    const reply: ReviewChatMessage = asked
      ? { id: old.length + 2, role: "assistant", ...base, text: "(Sample answer, no AI in sample mode.) Here is the kind of change I would propose.",
          proposal: { before: { check: item.check, params: item.params, plain }, after: { check: item.check, params: item.params, plain }, state: "open", can_apply: true } }
      : { id: old.length + 2, role: "assistant", ...base, text: "(Sample answer, no AI in sample mode.) Which PDF page says that?", proposal: null };
    all[id] = [...old, mine, reply];
    save(K.chat, all);
    audit("review_chat.message", id);
    return all[id];
  },

  async applyReviewChat(id: string, message_id: number): Promise<ReviewChatMessage[]> {
    if (!USING_MOCK) return (await call<{ messages: ReviewChatMessage[] }>(`/review-items/${encodeURIComponent(id)}/chat/apply`, post({ message_id }))).messages;
    const u = mockAllow("kb_reviewer");
    await wait(300);
    const item = await api.getReviewItem(id);
    const all = load<Record<string, ReviewChatMessage[]>>(K.chat, {});
    all[id] = (all[id] ?? []).map((m) => (m.id === message_id && m.proposal ? { ...m, proposal: { ...m.proposal, state: "applied" as const, can_apply: false } } : m));
    save(K.chat, all);
    const decision = { decision: "correct" as const, corrected_check: item.check, note: "Corrected in the chat.", reviewer: u.username, decided_at: now() };
    save(K.decisions, { ...load(K.decisions, {}), [id]: decision });
    audit("review_item.correct", `${id} (chat)`);
    return all[id];
  },

  // ---------------------------------------------------------------- policy upload (KB reviewer): the ONLY call that spends OpenAI credits
  async uploadPolicy(file: File, payer: string, drug: string): Promise<{ run_id: string }> {
    if (!USING_MOCK) {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("payer", payer);
      fd.append("drug", drug);
      return call("/policies", { method: "POST", body: fd });
    }
    mockAllow("kb_reviewer");
    await wait(600);
    const run_id = `run-${Date.now()}`;
    const match = mergedRecords().find((r) => r.payer.toLowerCase() === payer.toLowerCase() && r.drug.toLowerCase() === drug.trim().toLowerCase());
    save(K.runs, { ...load(K.runs, {}), [run_id]: { started: Date.now(), record_id: match?.record_id ?? null } });
    audit("policy.upload", file.name);
    return { run_id };
  },

  async getRun(id: string): Promise<Run> {
    if (!USING_MOCK) return call<Run>(`/runs/${encodeURIComponent(id)}`);
    const r = load<Record<string, { started: number; record_id: string | null }>>(K.runs, {})[id];
    if (!r) throw new ApiError(404, "NOT_FOUND", "No run with that id.");
    const steps = ["Queued", "Reading the PDF", "Finding the criteria", "Building the criteria tree", "Checking the output", "Saving the draft record"];
    const progress = Math.min(100, Math.round(((Date.now() - r.started) / 9000) * 100));
    if (progress >= 100) {
      return r.record_id
        ? { run_id: id, status: "done", progress: 100, step: "Draft rule record saved", record_id: r.record_id, error: null }
        : { run_id: id, status: "failed", progress: 100, step: "Stopped", record_id: null,
            error: "Sample mode only replays a drug and payer that already have a record. The real extractor runs once the backend is connected." };
    }
    return { run_id: id, status: progress < 8 ? "queued" : "running", progress,
      step: steps[Math.min(steps.length - 1, Math.floor(progress / 17))], record_id: null, error: null };
  },

  // ---------------------------------------------------------------- PA requests
  // Admin makes them, clinic staff check the chart, the KB reviewer sees which policies are missing.

  async paOptions(): Promise<PaOptions> {
    if (!USING_MOCK) return call<PaOptions>("/pa-requests/options");
    mockAllow("admin");
    return { drugs: [...new Set((recordsJson as RuleRecordSummary[]).map((r) => r.drug))].sort(), payers: PAYERS };
  },

  async listRequestPatients(): Promise<RequestPatient[]> {
    if (!USING_MOCK) return (await call<{ items: RequestPatient[] }>("/pa-requests/patients")).items;
    mockAllow("admin");
    await wait(200);
    const open = mockRequests().filter((r) => r.state !== "checked");
    return mockPatients().map((p) => ({
      patient_id: p.patient_id, display_name: p.display_name, sex: p.sex, birth_date: p.birth_date, age: p.age, disease: p.disease,
      icd10: p.icd10, requested_drug: p.requested_drug, payer: p.payer, plan_type: p.plan_type, request_date: p.request_date,
      requests: open.filter((r) => r.patient.patient_id === p.patient_id)
        .map((r) => ({ request_id: r.request_id, drug: r.drug, payer: r.payer, state: r.state })),
    })).sort((a, b) => a.display_name.localeCompare(b.display_name));
  },

  async createPaRequest(body: { patient_id: string; drug: string; payer: string }): Promise<PaRequest> {
    if (!USING_MOCK) return call<PaRequest>("/pa-requests", post(body));
    const u = mockAllow("admin");
    await wait(300);
    const drug = body.drug.trim();
    if (!drug) throw new ApiError(400, "BAD_DRUG", "Type the drug name.");
    if (!PAYERS.includes(body.payer)) throw new ApiError(400, "BAD_PAYER", "Pick one of the listed insurers.");
    if (mockRequests().some((r) => r.patient.patient_id === body.patient_id && r.payer === body.payer && norm(r.drug) === norm(drug) && r.state !== "checked")) {
      throw new ApiError(409, "DUPLICATE_REQUEST", `This patient already has an open request for ${drug} with ${body.payer}.`);
    }
    const row: StoredRequest = { request_id: `req-${Date.now()}`, patient_id: body.patient_id, drug, payer: body.payer, created_by: u.username, created_at: now() };
    save(K.requests, [...load<StoredRequest[]>(K.requests, []), row]);
    audit("pa_request.create", `${body.patient_id} ${drug} ${body.payer}`);
    return mockRequestOut(row);
  },

  async listPaRequests(): Promise<PaRequest[]> {
    if (!USING_MOCK) return (await call<{ items: PaRequest[] }>("/pa-requests")).items;
    mockAllow("clinic_staff");
    await wait(200);
    return mockRequests();
  },

  /** Runs the chart check for one request, against the approved rule record for its drug and payer. */
  async checkPaRequest(request_id: string): Promise<Evaluation> {
    if (!USING_MOCK) return call<Evaluation>(`/pa-requests/${encodeURIComponent(request_id)}/check`, { method: "POST" });
    mockAllow("clinic_staff");
    const r = mockRequests().find((x) => x.request_id === request_id);
    if (!r) throw new ApiError(404, "NOT_FOUND", "No request with that id.");
    if (!r.record_id) throw new ApiError(409, "NO_RECORD", `No rule record exists yet for ${r.drug} with ${r.payer}.`);
    return api.createEvaluation(r.patient.patient_id);
  },

  async listNeededPolicies(): Promise<NeededPolicy[]> {
    if (!USING_MOCK) return (await call<{ items: NeededPolicy[] }>("/pa-requests/needed")).items;
    mockAllow("kb_reviewer");
    const groups = new Map<string, NeededPolicy>();
    for (const r of [...mockRequests()].reverse()) {
      if (r.state !== "no_record") continue;
      const k = `${r.payer}|${norm(r.drug)}`;
      const g = groups.get(k) ?? { drug: r.drug, payer: r.payer, count: 0, since: r.created_at };
      g.count += 1;
      groups.set(k, g);
    }
    return [...groups.values()].sort((a, b) => a.since.localeCompare(b.since));
  },

  // ---------------------------------------------------------------- users (admin)
  async listUsers(): Promise<AdminUser[]> {
    if (!USING_MOCK) return (await call<{ items: AdminUser[] }>("/users")).items;
    mockAllow("admin");
    await wait(200);
    const saved = load<AdminUser[]>(K.users, []);
    const base = staticUsers();
    return [...base.map((u) => saved.find((s) => s.id === u.id) ?? u), ...saved.filter((s) => !base.some((b) => b.id === s.id))];
  },

  async createUser(body: { username: string; display_name: string; role: Role; password: string }): Promise<AdminUser> {
    if (!USING_MOCK) return call<AdminUser>("/users", post(body));
    mockAllow("admin");
    const all = await api.listUsers();
    const username = body.username.trim().toLowerCase();
    if (all.some((u) => u.username === username)) throw new ApiError(409, "USERNAME_TAKEN", "That username is already in use.");
    const u: AdminUser = { id: `u${Date.now()}`, username, display_name: body.display_name.trim(), role: body.role, is_active: true, created_at: now() };
    save(K.users, [...load<AdminUser[]>(K.users, []), u]);
    audit("user.create", u.username);
    return u;
  },

  async updateUser(id: string, patch: { role?: Role; is_active?: boolean }): Promise<AdminUser> {
    if (!USING_MOCK) return call<AdminUser>(`/users/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(patch) });
    const me = mockAllow("admin");
    const u = (await api.listUsers()).find((x) => x.id === id);
    if (!u) throw new ApiError(404, "NOT_FOUND", "No such user.");
    if (u.id === me.id) throw new ApiError(400, "SELF_CHANGE", "You can't change your own role or deactivate yourself.");
    const next = { ...u, ...patch };
    save(K.users, [...load<AdminUser[]>(K.users, []).filter((x) => x.id !== id), next]);
    audit(patch.is_active === false ? "user.deactivate" : patch.is_active ? "user.activate" : "user.role_change", u.username);
    return next;
  },

  // ---------------------------------------------------------------- audit (admin)
  async listAudit(): Promise<AuditRow[]> {
    if (!USING_MOCK) return (await call<{ items: AuditRow[] }>("/audit?limit=200")).items;
    mockAllow("admin");
    await wait(200);
    return auditRows().reverse();
  },

  async verifyAudit(): Promise<{ ok: boolean; checked: number; first_bad_id: number | null }> {
    if (!USING_MOCK) return call("/audit/verify");
    mockAllow("admin");
    await wait(700);
    return { ok: true, checked: auditRows().length, first_bad_id: null };
  },
};

/** Clear everything done in sample mode (the "reset demo data" link on the login page). */
export function resetMockData() {
  for (const k of [K.done, K.imported, K.decisions, K.chat, K.approvals, K.users, K.audit, K.runs, K.requests]) localStorage.removeItem(k);
}
