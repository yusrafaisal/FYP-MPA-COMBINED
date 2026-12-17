import type { RuleRecordSummary } from "./types";

/** Records loaded from the normalized folder (Claude-generated). They are never shown in the app. */
export const isGenerated = (r: RuleRecordSummary) => r.source === "repo";

/** Rule records people may see: approved (active), in use, uploaded in the app (or corrected from an upload), and only the
 *  newest version of each drug + payer + plan. Sample data has no source or in_use field, so those count as fine. */
export function activeLatest(records: RuleRecordSummary[]): RuleRecordSummary[] {
  const newest = new Map<string, RuleRecordSummary>();
  for (const r of records) {
    if (isGenerated(r) || r.status !== "active" || r.in_use === false) continue;
    const key = r.base_id ?? r.record_id;
    const have = newest.get(key);
    if (!have || (r.version ?? 1) > (have.version ?? 1)) newest.set(key, r);
  }
  return [...newest.values()];
}
