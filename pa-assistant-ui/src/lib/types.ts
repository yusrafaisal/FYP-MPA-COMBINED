// Shapes shared by the screens. Names follow contracts/api.md (C5) and
// Sakina's evaluation format (C4) exactly, so the real API drops in.

export type Role = "clinic_staff" | "kb_reviewer" | "admin";

export interface User {
  id: string;
  username: string;
  display_name: string;
  role: Role;
}

export type SdsResult = "Met" | "Not Met" | "Missing" | "Unclear" | "Not Applicable";

export interface EvaluationSummary {
  evaluation_id: string;
  created_at: string;
  root_result: SdsResult;
  root_result_if_attested: SdsResult;
  decision: "pass" | "fail" | "manual review";}

export interface PatientSummary {
  patient_id: string;
  display_name: string;
  sex: string;
  birth_date: string;
  age: number;
  disease: "ra" | "asthma" | "ad";
  icd10: string;
  requested_drug: string;
  payer: string;
  plan_type: string;
  record_id: string | null; // null = no rule record on file for this drug + payer
  request_date: string;
  scenario?: string; // sample data only
  last_evaluation: EvaluationSummary | null;
}

export interface Evidence {
  resource_type: string;
  resource_id: string;
  path: string;
  date: string | null;
  display: string;
  value: number | string | null;
  unit: string | null;
}

export interface CriterionNode {
  node_type: "criterion";
  key: string;
  criterion_id: string;
  text: string;
  check: string;
  result: SdsResult;
  reason_code: string;
  reason_text: string;
  evidence: Evidence[];
}

export interface GroupNode {
  node_type: "group";
  operator: "ALL" | "ANY";
  label: string | null;
  result: SdsResult;
  children: TreeNode[];
}

export type TreeNode = CriterionNode | GroupNode;

export interface OutstandingItem {
  key: string;
  text: string;
  result: SdsResult;
  reason_code: string;
  what_is_needed: string;
}

export interface Evaluation extends EvaluationSummary {
  format: string;
  matcher_version: string;
  patient_id: string;
  patient_file: string;
  record_id: string;
  record_status: string;
  sorted_record_sha256: string;
  indication_id: string;
  tier: string;
  therapy_phase: string | null;
  as_of: string;
  as_of_source: string;
  counts: Partial<Record<SdsResult, number>>;
  tree: GroupNode;
  outstanding: OutstandingItem[];
}

export interface RuleRecordSummary {
  record_id: string;
  drug: string;
  payer: string;
  plan_type: string;
  status: "draft" | "active";
  diseases: string[];
  indication_count: number;
  criteria_count: number;
  needs_review_count: number;
  has_patients: boolean;
  review_summary: ReviewSummary;
  base_id: string; version: number;
  in_use: boolean; 
  source: string;
  approved_into: string | null;
}


export interface CorrectionInfo {
  by: string;
  at: string;
  note: string;
  from_record: string;
  from_check: string;
  from_params: Record<string, unknown> | null;
}

export type ReviewGroupId = "check_pdf" | "needs_decision" | "note";

export interface ReviewSummary {
  check_pdf: number;
  needs_decision: number;
  note: number;
  rejected: number;
  blocking_open: number;
  can_approve: boolean;
  blocked_because: string | null;
  summary_text: string;
}

export interface PlainReason {
  group: ReviewGroupId;
  who: string;
  kind: string;
  text: string;
  detail: string;
}


export interface AuditRow {
  id: number;
  at: string;
  actor: string;
  role: Role;
  action: string;
  target: string;
  hash: string;
  prev_hash: string;
}

// ---------------------------------------------------------------- Day 2

export interface PolicySource {
  section: string | null;
  page: number | null;
  policy: string | null;
}

export interface RecordCriterion {
  node_type: "criterion";
  key: string;
  criterion_id: string;
  text: string;
  check: string;
  params: Record<string, unknown> | null;
  notes: string[];
  needs_review: boolean;
  review_reasons: string[];
  review_group?: ReviewGroupId | null;
  review_status?: "open" | "decided" | null;
  corrected?: CorrectionInfo | null;
  criticality: string | null;
  source: PolicySource;
}

export interface RecordGroup {
  node_type: "group";
  operator: "ALL" | "ANY";
  label: string | null;
  children: (RecordGroup | RecordCriterion)[];
}

export interface RuleRecordDetail {
  record_id: string;
  drug: string;
  requested_ingredient: string | null;
  payer: string;
  plan_type: string;
  status: "draft" | "active";
  approved_by?: string | null;
  approved_at?: string | null;
  policy: { policy_number: string | null; effective_date: string | null; retrieved_date: string | null; document_sha256: string | null };
  pdf_url: string | null;
  review_note: string | null;
  review_summary?: ReviewSummary;
  version?: number;
  source?: string;
  approved_into?: string | null;
  review?: { based_on: string; approved_by: string; approved_at: string; decisions: unknown[] } | null;
  indications: {
    indication_id: string;
    indication_name: string;
    disease: string | null;
    icd10_codes: string[];
    criteria_sets: { tier: string; therapy_phase: string | null; in_scope: boolean; root: RecordGroup }[];
  }[];
}

export type ReviewDecision = "approve" | "correct" | "reject";

export interface ReviewItem {
  item_id: string;
  record_id: string;
  drug: string;
  payer: string;
  key: string;
  criterion_id: string;
  text: string;
  check: string;
  params: Record<string, unknown> | null;
  notes: string[];
  reasons: string[];
  in_scope: boolean;
  indication_name: string;
  tier: string;
  phase: string |null ;
  source: PolicySource;
  pdf_url: string | null;
  group?: ReviewGroupId;
  group_label?: string;
  blocking?: boolean;
  plain_reasons?: PlainReason[];
  status: "open" | "decided";
  decision: null | {
    decision: ReviewDecision;
    corrected_check: string | null;
    corrected_params?: Record<string, unknown> | null;
    note: string;
    reviewer: string;
    decided_at: string;
  };
}

/** One message in the chat on a review item (the conversational Correct). */
export interface ReviewChatMessage {
  id: number;
  role: "user" | "assistant";
  author: string;
  text: string;
  at: string;
  proposal: null | {
    before: { check: string; params: Record<string, unknown> | null; plain: string };
    after: { check: string; params: Record<string, unknown> | null; plain: string };
    note?: string;
    override?: boolean;
    state: "open" | "applied" | "superseded";
    can_apply: boolean;
  };
}

export interface Run {
  run_id: string;
  status: "queued" | "running" | "done" | "failed";
  progress: number;
  step: string;
  record_id: string | null;
  error: string | null;
}

export interface AdminUser extends User {
  is_active: boolean;
  created_at: string;
}

export interface ImportResult {
  patient: PatientSummary;
  notes: string[]; // plain sentences: what was read from the file and what was not found
}

// ---------------------------------------------------------------- PA requests (added Dec 2026)

/** no_record = no approved rule record for this drug + payer yet; waiting = can be checked; checked = has a result */
export type RequestState = "no_record" | "waiting" | "checked";

export interface PaRequest {
  request_id: string;
  patient: { patient_id: string; display_name: string; age: number | null; sex: string | null; disease: string | null; icd10: string | null };
  drug: string;
  payer: string;
  created_at: string;
  created_by: string;
  record_id: string | null; // the active rule record the check will use; null = none exists yet
  state: RequestState;
  last_evaluation: EvaluationSummary | null;
}

/** A patient as the admin sees them: no chart results, plus the open requests made for them. */
export interface RequestPatient {
  patient_id: string;
  display_name: string;
  sex: string;
  birth_date: string;
  age: number;
  disease: "ra" | "asthma" | "ad";
  icd10: string;
  requested_drug: string;
  payer: string;
  plan_type: string;
  request_date: string;
  requests: { request_id: string; drug: string; payer: string; state: RequestState }[];
}

export interface PaOptions { drugs: string[]; payers: string[] }

/** A policy somebody asked for that nobody has uploaded yet (shown to the KB reviewer). */
export interface NeededPolicy { drug: string; payer: string; count: number; since: string }
