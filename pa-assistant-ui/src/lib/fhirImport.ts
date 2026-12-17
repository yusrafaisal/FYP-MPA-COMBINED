// Reads a Synthea FHIR bundle in the browser. Used ONLY in sample-data mode, so
// Import patient can be tried before the backend exists. With the real backend,
// the file goes to POST /patients/import and the backend reads it instead.
// Nothing here is tied to one disease or drug: names come from import_lookup.json
// (built from Sakina's vocab.json and the rule records).

import lookup from "@/mock/import_lookup.json";
import type { ImportResult, PatientSummary } from "./types";

type R = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

const PLAN_WORDS: [string, string][] = [["medi-cal", "medicaid"], ["medicaid", "medicaid"], ["medicare", "medicare"], ["commercial", "commercial"]];

function title(s: string) {
  return s.replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Synthea adds digits to names ("Brunilda665"): drop them for display. */
function cleanName(s: string) {
  return s.replace(/\d+/g, "").trim();
}

function ageOn(birth: string, date: string) {
  const [by, bm, bd] = birth.split("-").map(Number);
  const [y, m, d] = date.split("-").map(Number);
  return y - by - (m < bm || (m === bm && d < bd) ? 1 : 0);
}

function medName(mr: R): string {
  const c = mr.medicationCodeableConcept;
  return (c?.text || c?.coding?.[0]?.display || "").toString();
}

/** Insurer name written on a claim: insurer.display, else the claim's own coverage. */
function claimInsurer(eob: R): string | null {
  return eob.insurer?.display
    || eob.contained?.find((c: R) => c.resourceType === "Coverage")?.type?.text
    || null;
}

export function readBundle(bundle: R): ImportResult {
  if (bundle?.resourceType !== "Bundle" || !Array.isArray(bundle.entry)) {
    throw new Error("This file isn't a FHIR bundle (it needs resourceType \"Bundle\" and a list of entries).");
  }
  const res: R[] = bundle.entry.map((e: R) => e.resource).filter(Boolean);
  const of = (t: string) => res.filter((r) => r.resourceType === t);
  const notes: string[] = [];

  const pt = of("Patient")[0];
  if (!pt) throw new Error("No Patient in this file.");
  const nm = (pt.name ?? []).find((n: R) => n.use === "official") ?? pt.name?.[0] ?? {};
  const display_name = cleanName(`${(nm.given ?? []).join(" ")} ${nm.family ?? ""}`) || pt.id;

  // Requested drug: newest order for a drug we hold a policy for
  const names = lookup.drug_names as Record<string, string[]>;
  const orders = of("MedicationRequest")
    .map((mr) => ({ mr, name: medName(mr).toLowerCase(), date: (mr.authoredOn ?? "").slice(0, 10) }))
    .map((o) => ({ ...o, ingredient: Object.keys(names).find((i) => names[i].some((n) => o.name.includes(n))) }))
    .filter((o) => o.ingredient)
    .sort((a, b) => b.date.localeCompare(a.date));
  const req = orders[0];
  if (!req) notes.push("No order for a drug we hold a payer policy for, so there is nothing to check yet.");
  else notes.push(`Requested drug: ${medName(req.mr)}, ordered ${req.date}.`);
  const request_date = req?.date ?? new Date().toISOString().slice(0, 10);

  // Insurer: the claim closest to the request date
  const claims = of("ExplanationOfBenefit")
    .map((e) => ({ name: claimInsurer(e), date: (e.billablePeriod?.start ?? e.created ?? "").slice(0, 10) }))
    .filter((c) => c.name && c.date);
  const dist = (d: string) => Math.abs(Date.parse(d) - Date.parse(request_date));
  const claim = claims.sort((a, b) => dist(a.date) - dist(b.date))[0];
  const insurer = claim?.name ?? null;
  if (insurer) notes.push(`Insurer: ${insurer}, from the claim dated ${claim.date}.`);
  else notes.push("No insurance claim found, so the insurer is unknown.");

  const low = (insurer ?? "").toLowerCase();
  const payerSlug = Object.entries(lookup.payers as Record<string, string[]>).find(([, ws]) => ws.some((w) => low.includes(w)))?.[0] ?? null;
  const plan = PLAN_WORDS.find(([w]) => low.includes(w))?.[1] ?? null;

  const rec = req && payerSlug && plan
    ? lookup.records.find((r) => r.ingredient === req.ingredient && r.payer_slug === payerSlug && r.plan === plan)
    : undefined;
  const drugBrand = req ? title(names[req.ingredient!].find((n) => n !== req.ingredient) ?? req.ingredient!) : "No drug";
  if (req && !rec) notes.push(`No policy on file for ${drugBrand} + ${insurer ?? "unknown insurer"}.`);
  if (rec) notes.push(`Matched policy: ${rec.record_id}.`);

  // Disease from the problem list's ICD-10 codes
  const icd = of("Condition").flatMap((c) => (c.code?.coding ?? []) as R[])
    .filter((c) => String(c.system ?? "").includes("icd-10")).map((c) => String(c.code));
  const diseases = lookup.diseases as Record<string, string[]>;
  let disease: PatientSummary["disease"] | null = null;
  let icd10 = "";
  for (const code of icd) {
    const d = Object.keys(diseases).find((k) => diseases[k].some((p) => code.startsWith(p)));
    if (d) { disease = d as PatientSummary["disease"]; icd10 = code; break; }
  }
  if (!disease) throw new Error("No rheumatoid arthritis, asthma or atopic dermatitis diagnosis (ICD-10) in this file.");

  const insurerName = insurer ? insurer.replace(/\b(commercial|medicare|medicaid|medi-cal)\b/i, "").trim() : "Unknown";
  return {
    patient: {
      patient_id: pt.id,
      display_name,
      sex: pt.gender ?? "unknown",
      birth_date: pt.birthDate ?? "",
      age: pt.birthDate ? ageOn(pt.birthDate, request_date) : 0,
      disease,
      icd10: icd10 || "—",
      requested_drug: rec?.drug ?? drugBrand,
      payer: insurerName,
      plan_type: plan ? title(plan) : "—",
      record_id: rec?.record_id ?? null,
      request_date,
      last_evaluation: null,
    },
    notes,
  };
}
