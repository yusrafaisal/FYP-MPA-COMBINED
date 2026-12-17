import { CircleCheck, CircleDashed, CircleMinus, CircleQuestionMark, CircleX, type LucideIcon } from "lucide-react";
import type { PaRequest, ReviewGroupId, SdsResult } from "./types";

// The five SDS labels. Each has a colour AND an icon, so it still reads in
// black-and-white print or for colour-blind viewers.
export const LABELS: Record<SdsResult, {
  icon: LucideIcon; text: string; bg: string; fg: string; ring: string; hex: string; meaning: string;
}> = {
  "Met": { icon: CircleCheck, text: "Met", bg: "bg-mint", fg: "text-mint-deep", ring: "ring-mint-deep/25",
    hex: "#1f9d6b", meaning: "The chart shows this requirement is satisfied" },
  "Not Met": { icon: CircleX, text: "Not Met", bg: "bg-peach", fg: "text-peach-deep", ring: "ring-peach-deep/25",
    hex: "#e2552f", meaning: "The chart clearly fails this requirement" },
  "Missing": { icon: CircleDashed, text: "Missing", bg: "bg-butter", fg: "text-butter-deep", ring: "ring-butter-deep/25",
    hex: "#e0a82e", meaning: "Nothing usable in the chart yet" },
  "Unclear": { icon: CircleQuestionMark, text: "Unclear", bg: "bg-lavender", fg: "text-lavender-deep", ring: "ring-lavender-deep/25",
    hex: "#7c6cf0", meaning: "Data exists but can't give a clear answer" },
  "Not Applicable": { icon: CircleMinus, text: "Not Applicable", bg: "bg-slate-100", fg: "text-slate-500", ring: "ring-slate-400/25",
    hex: "#94a3b8", meaning: "Doesn't apply to this patient" },
};

export const LABEL_ORDER: SdsResult[] = ["Met", "Not Met", "Missing", "Unclear", "Not Applicable"];

/** The big headline on the evaluation screen, built from both overall answers. */
export function verdict(root: SdsResult, ifSigned: SdsResult) {
  if (root === "Met") return { short: "Meets all", title: "Meets every requirement", sub: "Ready to submit", tone: "mint" as const };
  if (ifSigned === "Met") return { short: "Ready once signed", title: "Ready once the doctor signs", sub: "Only signatures are outstanding", tone: "mint" as const };
  if (ifSigned === "Not Met") return { short: "Doesn't meet", title: "Doesn't meet this policy", sub: "The chart clearly fails a requirement", tone: "peach" as const };
  if (ifSigned === "Missing") return { short: "Docs missing", title: "Documents still missing", sub: "Add the items below, then check again", tone: "butter" as const };
  if (ifSigned === "Unclear") return { short: "Needs a look", title: "Needs a closer look", sub: "Some chart data can't be read clearly", tone: "lavender" as const };
  return { short: "Not applicable", title: "Policy doesn't apply", sub: "No requirement applies to this patient", tone: "sky" as const };
}

export const DISEASE: Record<string, { name: string; tint: string; deep: string }> = {
  ra: { name: "Rheumatoid arthritis", tint: "bg-peach", deep: "text-peach-deep" },
  asthma: { name: "Asthma", tint: "bg-sky", deep: "text-sky-deep" },
  ad: { name: "Atopic dermatitis", tint: "bg-lavender", deep: "text-lavender-deep" },
};

export function fmtDate(iso: string | null | undefined) {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? iso + "T00:00:00Z" : iso);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function initials(name: string) {
  return name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
}

const AVATAR_TINTS = ["bg-lavender text-lavender-deep", "bg-mint text-mint-deep", "bg-peach text-peach-deep",
  "bg-sky text-sky-deep", "bg-butter text-butter-deep"];
export function avatarTint(seed: string) {
  let h = 0;
  for (const c of seed) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return AVATAR_TINTS[h % AVATAR_TINTS.length];
}

/** The 13 check types from Sakina's sorted record format (contracts/sorted_record_format.md). */
export const CHECK_TYPES: { id: string; plain: string }[] = [
  { id: "diagnosis", plain: "Has the diagnosis (and severity)" },
  { id: "age", plain: "Age limit" },
  { id: "prescriber_specialty", plain: "Prescribed by the right specialist" },
  { id: "prior_therapy", plain: "Tried other drugs first" },
  { id: "current_therapy", plain: "Currently taking a drug" },
  { id: "no_concurrent_drug", plain: "Not combined with a forbidden drug" },
  { id: "lab_threshold", plain: "Lab or score above or below a value" },
  { id: "event_count", plain: "Number of events (e.g. flare-ups) in a period" },
  { id: "procedure", plain: "Had a test or procedure" },
  { id: "dosing", plain: "Dose within the label" },
  { id: "response", plain: "Improved on the drug (renewals)" },
  { id: "attestation", plain: "Doctor's signed statement" },
  { id: "other", plain: "Not in chart data (needs a document)" },
];
export const checkPlain = (id: string) => CHECK_TYPES.find((c) => c.id === id)?.plain ?? id.replace(/_/g, " ");

/** Review groups: red = check against the PDF, yellow = needs a decision, grey = note (does not block). */
export const GROUP_PILL: Record<ReviewGroupId, { label: string; cls: string }> = {
  check_pdf: { label: "Check against the PDF", cls: "bg-peach text-peach-deep" },
  needs_decision: { label: "Needs a decision", cls: "bg-butter text-butter-deep" },
  note: { label: "Note", cls: "bg-canvas text-ink-soft" },
};

/** Check types a KB reviewer can correct to (the backend refuses the rest). The first four need details. */
export const CORRECTABLE = ["age", "prior_therapy", "current_therapy", "no_concurrent_drug", "attestation", "other"] as const;

/** Label for the part of a policy a set of criteria applies to. Never defaults to "Renewal": a set with no
 *  phase applies to first requests and renewals alike. */
export function phaseLabel(phase: string | null | undefined) {
  if (phase === "initial") return "First request";
  if (phase === "continuation") return "Renewal";
  if (phase == null || phase === "") return "First request and renewal";
  return phase.replace(/_/g, " ");
}

/** Where a request stands, used by the dashboard tiles and the request list so both always agree. */
export type PatientStatus = "waiting" | "ready" | "docs" | "notmet" | "nopolicy";
export function requestStatus(r: PaRequest): PatientStatus {
  if (r.state === "no_record") return "nopolicy";
  const e = r.last_evaluation;
  if (!e) return "waiting";
  if (e.decision === "pass") return "ready";
  if (e.root_result_if_attested === "Not Met") return "notmet";
  return "docs";
}
export const STATUS_LABEL: Record<PatientStatus, string> = {
  waiting: "Waiting for a check",
  ready: "Ready to submit",
  docs: "Need documents or review",
  notmet: "Don't meet policy",
  nopolicy: "No rule record yet",
};

/** The five insurers the backend knows (same list as the Upload page). */
export const PAYERS = ["UnitedHealthcare", "Cigna", "Humana", "Blue Shield of California", "Blue Shield of California Medi-Cal"];

/** Best guess of the insurer in the list for a payer name and plan taken from a patient's chart. */
export function payerChoice(payer: string, plan: string, choices: string[] = PAYERS) {
  const p = payer.toLowerCase();
  const want = p.includes("united") ? "UnitedHealthcare" : p.includes("cigna") ? "Cigna" : p.includes("humana") ? "Humana"
    : p.includes("blue shield") ? (plan.toLowerCase().includes("medi") ? "Blue Shield of California Medi-Cal" : "Blue Shield of California") : "";
  return choices.includes(want) ? want : choices[0] ?? "";
}
