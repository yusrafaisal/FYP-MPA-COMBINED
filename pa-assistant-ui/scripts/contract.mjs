// Shape checks for contracts/api.md (C5) and Sakina's evaluation format (C4).
// Used by check-mock.mjs (sample data) and check-api.mjs (real backend), so both
// are held to the same rules. Each function returns a list of problems ([] = fine).

export const LABELS = ["Met", "Not Met", "Missing", "Unclear", "Not Applicable"];
export const ROLES = ["clinic_staff", "kb_reviewer", "admin"];
export const REASONS = {
  VALUE_OK: "Met", ABSENT_CONFIRMED: "Met", VALUE_FAILS: "Not Met", NO_DATA: "Missing",
  OUTSIDE_WINDOW: "Missing", ATTESTATION_REQUIRED: "Missing", NOT_IN_STRUCTURED_DATA: "Missing",
  CONFLICTING_DATA: "Unclear", UNIT_MISMATCH: "Unclear", INSUFFICIENT_DETAIL: "Unclear",
  CODE_PARTIAL_MATCH: "Unclear", APPLIES_WHEN_FALSE: "Not Applicable",
};

function need(obj, fields, where, out) {
  if (!obj || typeof obj !== "object") { out.push(`${where}: expected an object`); return; }
  for (const f of fields) if (!(f in obj)) out.push(`${where}: missing field "${f}"`);
}

export function checkUser(u, where = "User") {
  const out = [];
  need(u, ["id", "username", "display_name", "role"], where, out);
  if (u && !ROLES.includes(u.role)) out.push(`${where}: role "${u.role}" is not one of ${ROLES.join(", ")}`);
  return out;
}

export function checkEvaluationSummary(e, where) {
  const out = [];
  need(e, ["evaluation_id", "created_at", "root_result", "root_result_if_attested", "decision"], where, out);
  if (!e) return out;
  for (const f of ["root_result", "root_result_if_attested"])
    if (!LABELS.includes(e[f])) out.push(`${where}.${f}: "${e[f]}" is not one of the five SDS labels`);
  if (!["pass", "fail", "manual review"].includes(e.decision))
    out.push(`${where}.decision: must be pass, fail or manual review`);
  const expected = e.root_result_if_attested === "Met" ? "pass"
    : e.root_result_if_attested === "Unclear" ? "manual review" : "fail";
  if (e.decision !== expected)
    out.push(`${where}: decision must be ${expected} when root_result_if_attested is ${e.root_result_if_attested}`);
  return out;
}

export function checkPatient(p, where = "PatientSummary") {
  const out = [];
  need(p, ["patient_id", "display_name", "sex", "birth_date", "age", "disease", "icd10", "requested_drug",
    "payer", "plan_type", "record_id", "request_date", "last_evaluation"], where, out);
  if (p && !["ra", "asthma", "ad"].includes(p.disease)) out.push(`${where}.disease: "${p.disease}" must be ra, asthma or ad`);
  if (p && p.record_id !== null && typeof p.record_id !== "string") out.push(`${where}.record_id: must be a record id or null (no policy on file)`);
  if (p?.last_evaluation) out.push(...checkEvaluationSummary(p.last_evaluation, `${where}.last_evaluation`));
  return out;
}

function walk(node, where, out, leaves) {
  if (node?.node_type === "group") {
    need(node, ["operator", "label", "result", "children"], where, out);
    if (!["ALL", "ANY"].includes(node.operator)) out.push(`${where}.operator: must be ALL or ANY`);
    if (!LABELS.includes(node.result)) out.push(`${where}.result: "${node.result}" is not an SDS label`);
    (node.children ?? []).forEach((c, i) => walk(c, `${where}.children[${i}]`, out, leaves));
  } else if (node?.node_type === "criterion") {
    need(node, ["key", "criterion_id", "text", "check", "result", "reason_code", "reason_text", "evidence"], where, out);
    if (!LABELS.includes(node.result)) out.push(`${where}.result: "${node.result}" is not an SDS label`);
    if (REASONS[node.reason_code] && REASONS[node.reason_code] !== node.result)
      out.push(`${where}: reason ${node.reason_code} belongs to ${REASONS[node.reason_code]}, not ${node.result}`);
    if (node.result === "Met" && node.reason_code !== "ABSENT_CONFIRMED" && !node.evidence?.length)
      out.push(`${where}: a Met result needs at least one evidence item`);
    (node.evidence ?? []).forEach((x, i) =>
      need(x, ["resource_type", "resource_id", "path", "date", "display", "value", "unit"], `${where}.evidence[${i}]`, out));
    leaves.push(node);
  } else {
    out.push(`${where}: node_type must be group or criterion`);
  }
}

export function checkEvaluation(e, where = "Evaluation") {
  const out = checkEvaluationSummary(e, where);
  need(e, ["patient_id", "record_id", "record_status", "as_of", "therapy_phase", "counts", "tree", "outstanding",
    "matcher_version", "sorted_record_sha256", "indication_id", "tier", "as_of_source"], where, out);
  if (!e?.tree) return out;
  const leaves = [];
  walk(e.tree, `${where}.tree`, out, leaves);
  if (e.tree.result !== e.root_result) out.push(`${where}: tree.result (${e.tree.result}) differs from root_result (${e.root_result})`);
  const counts = {};
  for (const l of leaves) counts[l.result] = (counts[l.result] ?? 0) + 1;
  for (const r of LABELS) if ((counts[r] ?? 0) !== (e.counts?.[r] ?? 0))
    out.push(`${where}.counts["${r}"] is ${e.counts?.[r] ?? 0} but the tree has ${counts[r] ?? 0}`);
  (e.outstanding ?? []).forEach((o, i) => {
    need(o, ["key", "text", "result", "reason_code", "what_is_needed"], `${where}.outstanding[${i}]`, out);
    if (!["Not Met", "Missing", "Unclear"].includes(o.result)) out.push(`${where}.outstanding[${i}]: only Not Met, Missing or Unclear belong here`);
  });
  return out;
}

export function checkRuleRecord(r, where = "RuleRecordSummary") {
  const out = [];
  need(r, ["record_id", "drug", "payer", "plan_type", "status", "diseases", "indication_count",
    "criteria_count", "needs_review_count", "has_patients"], where, out);
  if (r && !["draft", "active"].includes(r.status)) out.push(`${where}.status: must be draft or active`);
  return out;
}

export function checkAuditRow(a, where = "AuditRow") {
  const out = [];
  need(a, ["id", "at", "actor", "role", "action", "target", "hash", "prev_hash"], where, out);
  return out;
}

export const CHECKS = ["diagnosis", "age", "prescriber_specialty", "prior_therapy", "current_therapy", "no_concurrent_drug",
  "lab_threshold", "event_count", "procedure", "dosing", "response", "attestation", "other"];

function checkSource(src, where, out) {
  need(src, ["section", "page", "policy"], where, out);
}

export function checkReviewItem(i, where = "ReviewItem") {
  const out = [];
  need(i, ["item_id", "record_id", "drug", "payer", "key", "criterion_id", "text", "check", "params", "notes", "reasons",
    "in_scope", "indication_name", "tier", "phase", "source", "status", "decision"], where, out);
  if (!i) return out;
  if (!CHECKS.includes(i.check)) out.push(`${where}.check: "${i.check}" is not one of the 13 check types`);
  checkSource(i.source, `${where}.source`, out);
  if (!["open", "decided"].includes(i.status)) out.push(`${where}.status: must be open or decided`);
  if ((i.status === "decided") !== !!i.decision) out.push(`${where}: decision must be set exactly when status is decided`);
  if (i.decision) {
    need(i.decision, ["decision", "corrected_check", "note", "reviewer", "decided_at"], `${where}.decision`, out);
    if (!["approve", "correct", "reject"].includes(i.decision.decision)) out.push(`${where}.decision.decision: approve, correct or reject`);
  }
  return out;
}

function walkRecord(n, where, out) {
  if (n?.node_type === "group") {
    need(n, ["operator", "label", "children"], where, out);
    (n.children ?? []).forEach((c, i) => walkRecord(c, `${where}.children[${i}]`, out));
  } else if (n?.node_type === "criterion") {
    need(n, ["key", "criterion_id", "text", "check", "params", "notes", "needs_review", "review_reasons", "source"], where, out);
    checkSource(n.source, `${where}.source`, out);
  } else out.push(`${where}: node_type must be group or criterion`);
}

export function checkRuleRecordDetail(r, where = "RuleRecordDetail") {
  const out = [];
  need(r, ["record_id", "drug", "payer", "plan_type", "status", "policy", "indications"], where, out);
  (r?.indications ?? []).forEach((ind, i) => {
    need(ind, ["indication_id", "indication_name", "criteria_sets"], `${where}.indications[${i}]`, out);
    (ind.criteria_sets ?? []).forEach((cs, j) => {
      need(cs, ["tier", "therapy_phase", "in_scope", "root"], `${where}.indications[${i}].criteria_sets[${j}]`, out);
      if (cs.root) walkRecord(cs.root, `${where}.indications[${i}].criteria_sets[${j}].root`, out);
    });
  });
  return out;
}

export function checkAdminUser(u, where = "AdminUser") {
  const out = checkUser(u, where);
  need(u, ["is_active", "created_at"], where, out);
  return out;
}

export function checkRun(r, where = "Run") {
  const out = [];
  need(r, ["run_id", "status", "progress", "step", "record_id", "error"], where, out);
  if (r && !["queued", "running", "done", "failed"].includes(r.status)) out.push(`${where}.status: queued, running, done or failed`);
  return out;
}
