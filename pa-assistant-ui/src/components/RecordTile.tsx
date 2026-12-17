import Link from "next/link";
import type { RuleRecordSummary } from "@/lib/types";

/** Coloured card for one rule record version; opens the record viewer. */
export function RecordTile({ r, open }: { r: RuleRecordSummary; open?: number }) {
  const tint = r.diseases.includes("asthma") ? "bg-sky" : r.diseases.includes("ra") ? "bg-peach" : "bg-lavender";
  const flagged = open ?? r.needs_review_count;
  return (
    <Link href={`/rule-records/${r.record_id}`}
      className={`relative block rounded-3xl p-4 transition hover:-translate-y-0.5 hover:shadow-[var(--shadow-lift)] ${tint}`}>
      <p className="text-base font-extrabold">
        {r.drug}{r.version != null && <span className="ml-1.5 text-xs font-bold text-ink/40">v{r.version}</span>}
      </p>
      <p className="text-xs text-ink-soft">{r.payer} · {r.plan_type}</p>
      <div className="mt-4 flex flex-wrap items-center gap-1.5 text-[11px] font-bold">
        <span className="rounded-full bg-white/80 px-2 py-0.5">{r.criteria_count} criteria</span>
        {flagged > 0 && <span className="rounded-full bg-white/80 px-2 py-0.5 text-peach-deep">{flagged} to review</span>}
        <StatusChip r={r} />
      </div>
    </Link>
  );
}

/** "In use" when the backend says patient checks use this version, otherwise its Draft / Active status. */
export function StatusChip({ r }: { r: RuleRecordSummary }) {
  if (r.in_use) return <span className="rounded-full bg-mint-deep px-2 py-0.5 text-white">In use</span>;
  return (
    <span className={`rounded-full px-2 py-0.5 ${r.status === "active" ? "bg-mint-deep text-white" : "bg-ink/80 text-white"}`}>
      {r.status === "active" ? "Active" : "Draft"}
    </span>
  );
}
