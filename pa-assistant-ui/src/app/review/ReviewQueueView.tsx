"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { FileText, FilePlus2, Inbox, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/labels";
import { isGenerated } from "@/lib/records";
import type { RuleRecordSummary } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { Greeting } from "../home/HomeView";
import { LoadError, StatTile } from "@/components/ui";

type Filter = "review" | "ready";

/** KB reviewer landing page: the policies you uploaded that still need you, plus the policies others asked for.
 *  Records generated from the normalized folder are never listed. Flagged items are opened from the record page. */
export default function ReviewQueueView() {
  const { user } = useAuth();
  const [version, setVersion] = useState(0);
  const items = useLoad(() => api.listReviewItems(), [version]);
  const records = useLoad(api.listRuleRecords);
  const needed = useLoad(api.listNeededPolicies, [version]);
  const [filter, setFilter] = useState<Filter>("review");

  // Only uploaded drafts. The backend already keeps notes out of the open items, so every open item here needs a decision.
  const rows = useMemo(() => {
    const openBy = new Map<string, number>();
    for (const i of items.data ?? []) {
      if (i.status === "open" && i.group !== "note") openBy.set(i.record_id, (openBy.get(i.record_id) ?? 0) + 1);
    }
    return (records.data ?? []).filter((rec) => !isGenerated(rec) && rec.status === "draft" && !rec.approved_into).map((rec) => {
      const open = openBy.get(rec.record_id) ?? 0;
      const ready = open === 0 && (rec.review_summary ? rec.review_summary.can_approve : true);
      return { rec, open, ready };
    });
  }, [items.data, records.data]);

  const toReview = rows.filter((r) => r.open > 0);
  const ready = rows.filter((r) => r.ready);
  const shown = (filter === "review" ? toReview : ready).sort((a, b) => b.open - a.open || a.rec.drug.localeCompare(b.rec.drug));
  const loading = items.loading || records.loading;

  return (
    <>
      <Greeting name={user?.display_name ?? ""} line="">
        <Link href="/upload" className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white hover:bg-brand-dark">Upload a policy</Link>
      </Greeting>

      <div className="mb-5 grid grid-cols-1 gap-5 sm:grid-cols-2">
        <FilterTile active={filter === "review"} onClick={() => setFilter("review")}>
          <StatTile label="To review" value={loading ? "…" : toReview.length} unit="policies" icon={Inbox} tint="bg-peach" deep="text-peach-deep" />
        </FilterTile>
        <FilterTile active={filter === "ready"} onClick={() => setFilter("ready")}>
          <StatTile label="Ready to approve" value={loading ? "…" : ready.length} unit="policies" icon={ShieldCheck} tint="bg-lavender" deep="text-lavender-deep" delay={60} />
        </FilterTile>
      </div>

      {(needed.data ?? []).length > 0 && (
        <section className="card rise mb-5 p-5" style={{ animationDelay: "100ms" }}>
          <h2 className="text-lg font-bold">Policies requested</h2>
          <p className="mb-3 text-xs text-ink-soft">Drug and insurer combinations that someone asked for and that have no approved rule record yet</p>
          <ul className="grid gap-2">
            {(needed.data ?? []).map((n) => (
              <li key={`${n.payer}|${n.drug}`} className="flex flex-wrap items-center gap-3 rounded-2xl bg-canvas p-3">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-butter text-butter-deep"><FilePlus2 size={18} /></span>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-bold">{n.drug} · {n.payer}</p>
                  <p className="text-xs text-ink-soft">{n.count} request{n.count === 1 ? "" : "s"} waiting · since {fmtDate(n.since)}</p>
                </div>
                <Link href={`/upload?payer=${encodeURIComponent(n.payer)}&drug=${encodeURIComponent(n.drug)}`}
                  className="rounded-full bg-ink px-4 py-2 text-xs font-bold text-white hover:bg-brand-dark">Upload policy</Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {(items.error || records.error || needed.error) && (
        <LoadError message={(items.error || records.error || needed.error) as string} onRetry={() => setVersion((v) => v + 1)} />
      )}
      {loading && <p className="card p-6 text-ink-soft">Loading…</p>}
      {!loading && shown.length === 0 && (
        <div className="card dotted p-10 text-center text-ink-soft">
          {filter === "review" ? "Nothing to review. Every flagged criterion has a decision." : "Nothing is waiting for your approval."}
        </div>
      )}

      <ul className="grid gap-2.5">
        {shown.map(({ rec, open, ready: isReady }) => (
          <RecordRow key={rec.record_id} rec={rec} open={open} ready={isReady} />
        ))}
      </ul>
    </>
  );
}

function FilterTile({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick} aria-pressed={active}
      className={`rounded-[1.75rem] text-left transition ${active ? "ring-2 ring-ink" : "opacity-90 hover:opacity-100"}`}>
      {children}
    </button>
  );
}

function RecordRow({ rec, open, ready }: { rec: RuleRecordSummary; open: number; ready: boolean }) {
  const tint = rec.diseases.includes("asthma") ? "bg-sky text-sky-deep" : rec.diseases.includes("ra") ? "bg-peach text-peach-deep" : "bg-lavender text-lavender-deep";
  return (
    <li>
      <Link href={`/rule-records/${rec.record_id}`}
        className="card flex flex-wrap items-center gap-3 p-3.5 transition hover:shadow-[var(--shadow-lift)]">
        <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-2xl ${tint}`}><FileText size={18} /></span>
        <p className="min-w-0 flex-1 truncate font-bold">{rec.drug} · {rec.payer} · {rec.plan_type}</p>
        {open > 0
          ? <span className="rounded-full bg-peach px-3 py-1 text-[11px] font-bold text-peach-deep">{open} to review</span>
          : ready
            ? <span className="rounded-full bg-mint px-3 py-1 text-[11px] font-bold text-mint-deep">Ready to approve</span>
            : <span className="rounded-full bg-canvas px-3 py-1 text-[11px] font-bold text-ink-soft">Nothing to review</span>}
      </Link>
    </li>
  );
}
