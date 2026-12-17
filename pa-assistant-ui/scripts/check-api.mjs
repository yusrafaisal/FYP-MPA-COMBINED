// npm run check:api -- http://localhost:8000
// Integration smoke test for Day 3. Calls the real backend the way the UI does and
// checks every answer against the contract, including who may call what (SDS 4.5).
//
// Read-only except one POST /evaluations (plain code, no AI). It NEVER calls
// POST /policies (spends OpenAI credits), approve, review decisions, import or user changes.
import {
  checkAdminUser, checkAuditRow, checkEvaluation, checkPatient, checkReviewItem, checkRuleRecord,
  checkRuleRecordDetail, checkUser,
} from "./contract.mjs";

const BASE = process.argv[2] ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const USERS = { clinic_staff: "ayesha", kb_reviewer: "daniyal", admin: "zara" };
const PASSWORD = process.env.DEMO_PASSWORD ?? "demo123";
let failed = 0;

function report(name, problems) {
  if (problems.length) { failed++; console.log(`✗ ${name}\n    ${problems.slice(0, 8).join("\n    ")}`); }
  else console.log(`✓ ${name}`);
}
const errorShape = (r) => (r.json?.error?.code && r.json?.error?.message ? [] : ['error body must be {"error": {"code", "message"}}']);
const status = (r, want) => (r.status === want ? [] : [`status ${r.status} (expected ${want})`]);

async function session(username) {
  let cookie = "";
  const call = async (method, path, body) => {
    const res = await fetch(BASE + path, {
      method, headers: { "Content-Type": "application/json", ...(cookie && { Cookie: cookie }) },
      body: body ? JSON.stringify(body) : undefined,
    });
    const set = res.headers.get("set-cookie");
    if (set) cookie = set.split(";")[0];
    const text = await res.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { /* not JSON */ }
    return { status: res.status, json };
  };
  const r = await call("POST", "/auth/login", { username, password: PASSWORD });
  report(`POST /auth/login as ${username}`, r.status !== 200 ? [`status ${r.status}`] : checkUser(r.json?.user, "user"));
  return call;
}

/** A role that the SDS doesn't allow must get 403 with the error shape. */
async function refused(call, who, path) {
  const r = await call("GET", path);
  report(`${who} refused at ${path} (403)`, r.status === 403 ? errorShape(r) : [`status ${r.status}`]);
}

try {
  const anon = await fetch(BASE + "/me");
  const anonBody = await anon.json().catch(() => null);
  report("GET /me without login is 401", anon.status !== 401 ? [`status ${anon.status}`] : errorShape({ json: anonBody }));

  // ------------------------------------------------ clinic staff
  const staff = await session(USERS.clinic_staff);
  let r = await staff("GET", "/me");
  report("GET /me", r.status !== 200 ? [`status ${r.status}`] : checkUser(r.json));

  r = await staff("GET", "/patients");
  const patients = r.json?.items ?? [];
  report(`GET /patients (${patients.length})`, r.status !== 200 ? [`status ${r.status}`]
    : !patients.length ? ["no patients loaded"] : patients.flatMap((p, i) => checkPatient(p, `items[${i}]`)));

  const withPolicy = patients.find((p) => p.record_id);
  if (withPolicy) {
    r = await staff("POST", "/evaluations", { patient_id: withPolicy.patient_id });
    report(`POST /evaluations for ${withPolicy.patient_id}`, r.status !== 201 ? status(r, 201) : checkEvaluation(r.json));
    const id = r.json?.evaluation_id;
    if (id) {
      r = await staff("GET", `/evaluations/${id}`);
      report("GET /evaluations/{id}", r.status !== 200 ? status(r, 200) : checkEvaluation(r.json));
    }
    r = await staff("GET", `/evaluations?patient_id=${encodeURIComponent(withPolicy.patient_id)}`);
    report("GET /evaluations?patient_id=", r.status !== 200 ? status(r, 200) : (r.json?.items ? [] : ["missing items"]));
  }

  r = await staff("GET", "/rule-records");
  const recs = r.json?.items ?? [];
  report("clinic staff can read GET /rule-records", r.status !== 200 ? status(r, 200) : recs.flatMap((x, i) => checkRuleRecord(x, `items[${i}]`)));
  await refused(staff, "clinic staff", "/review-items");
  await refused(staff, "clinic staff", "/users");
  await refused(staff, "clinic staff", "/audit");
  await staff("POST", "/auth/logout");

  // ------------------------------------------------ KB reviewer
  const kb = await session(USERS.kb_reviewer);
  r = await kb("GET", "/rule-records");
  report(`GET /rule-records (${(r.json?.items ?? []).length})`, r.status !== 200 ? status(r, 200)
    : (r.json?.items ?? []).flatMap((x, i) => checkRuleRecord(x, `items[${i}]`)));
  if (recs[0]) {
    r = await kb("GET", `/rule-records/${recs[0].record_id}`);
    report("GET /rule-records/{id}", r.status !== 200 ? status(r, 200) : checkRuleRecordDetail(r.json));
    const pdf = await fetch(`${BASE}/rule-records/${recs[0].record_id}/pdf`, { headers: {} });
    report("GET /rule-records/{id}/pdf without login is 401", pdf.status === 401 ? [] : [`status ${pdf.status}`]);
  }
  r = await kb("GET", "/review-items?status=open");
  const items = r.json?.items ?? [];
  report(`GET /review-items (${items.length})`, r.status !== 200 ? status(r, 200) : items.flatMap((x, i) => checkReviewItem(x, `items[${i}]`)));
  if (items[0]) {
    r = await kb("GET", `/review-items/${items[0].item_id}`);
    report("GET /review-items/{id}", r.status !== 200 ? status(r, 200) : checkReviewItem(r.json));
    const rec = items[0].record_id;
    r = await kb("POST", `/rule-records/${rec}/approve`, { note: "check-api: must be refused" });
    report("approve refused while items are open (409)", r.status === 409 ? errorShape(r) : [`status ${r.status}`]);
  }
  await refused(kb, "KB reviewer", "/patients");
  await refused(kb, "KB reviewer", "/users");

  // ------------------------------------------------ admin
  const admin = await session(USERS.admin);
  r = await admin("GET", "/users");
  report("GET /users", r.status !== 200 ? status(r, 200) : (r.json?.items ?? []).flatMap((u, i) => checkAdminUser(u, `items[${i}]`)));
  r = await admin("GET", "/audit?limit=50");
  report("GET /audit", r.status !== 200 ? status(r, 200) : (r.json?.items ?? []).flatMap((a, i) => checkAuditRow(a, `items[${i}]`)));
  r = await admin("GET", "/audit/verify");
  report("GET /audit/verify", r.status !== 200 ? status(r, 200) : r.json?.ok === true ? [] : [`chain check says ${JSON.stringify(r.json)}`]);
  await refused(admin, "admin", "/patients");
  await refused(admin, "admin", "/rule-records");
} catch (e) {
  failed++;
  console.log(`✗ Couldn't reach ${BASE}: ${e.message}`);
}

console.log(failed ? `\n${failed} check(s) failed against ${BASE}` : `\nAll checks passed against ${BASE}`);
process.exit(failed ? 1 : 0);
