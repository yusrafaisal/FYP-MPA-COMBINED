// npm run check:mock
// Checks that every sample-data file in src/mock matches the contract,
// so the screens are never built on a shape the real API won't return.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { checkEvaluation, checkPatient, checkReviewItem, checkRuleRecord, checkRuleRecordDetail } from "./contract.mjs";

const dir = new URL("../src/mock/", import.meta.url).pathname;
const read = (f) => JSON.parse(readFileSync(join(dir, f), "utf8"));
const problems = [];

read("patients.json").forEach((p, i) => problems.push(...checkPatient(p, `patients[${i}]`)));
read("rule_records.json").forEach((r, i) => problems.push(...checkRuleRecord(r, `rule_records[${i}]`)));
for (const f of readdirSync(join(dir, "evaluations"))) problems.push(...checkEvaluation(read(`evaluations/${f}`), f));

const pub = new URL("../public/mock/", import.meta.url).pathname;
JSON.parse(readFileSync(join(pub, "review_items.json"), "utf8")).forEach((i, n) => problems.push(...checkReviewItem(i, `review_items[${n}]`)));
for (const f of readdirSync(join(pub, "records"))) problems.push(...checkRuleRecordDetail(JSON.parse(readFileSync(join(pub, "records", f), "utf8")), f));

if (problems.length) {
  console.error(`✗ ${problems.length} problem(s):\n  ` + problems.join("\n  "));
  process.exit(1);
}
console.log("✓ All sample data matches the contract");
