import Link from "next/link";
import type { RuleRecordSummary } from "@/lib/types";

/** Coloured card for one rule record; opens the record viewer. */
export function RecordTile({ r, n, open }: { r: RuleRecordSummary; n?: number; open?: number }) {
  const tint = r.diseases.includes("asthma") ? "bg-sky" : r.diseases.includes("ra") ? "bg-peach" : "bg-lavender";
  const flagged = open ?? r.needs_review_count;
  return (
    <Link href={`/rule-records/${r.record_id}`}
      className={`relative block rounded-3xl p-4 transition hover:-translate-y-0.5 hover:shadow-[var(--shadow-lift)] ${tint}`}>
      {n && <span className="absolute right-4 top-3 text-xs font-bold text-ink/30">{String(n).padStart(2, "0")}</span>}
      <p className="text-base font-extrabold">{r.drug}</p>
      <p className="text-xs text-ink-soft">{r.payer} · {r.plan_type}</p>
      <div className="mt-4 flex flex-wrap items-center gap-1.5 text-[11px] font-bold">
        <span className="rounded-full bg-white/80 px-2 py-0.5">{r.criteria_count} criteria</span>
        {flagged > 0 && <span className="rounded-full bg-white/80 px-2 py-0.5 text-peach-deep">{flagged} to review</span>}
        <span className={`rounded-full px-2 py-0.5 ${r.status === "active" ? "bg-mint-deep text-white" : "bg-ink/80 text-white"}`}>
          {r.status === "active" ? "Active" : "Draft"}
        </span>
      </div>
    </Link>
  );
}
