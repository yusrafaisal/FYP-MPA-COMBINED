"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ClipboardCheck, FileText, Inbox, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { RuleRecordSummary } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { Greeting } from "../home/HomeView";
import { LoadError, StatTile } from "@/components/ui";

type Filter = "review" | "ready" | "all";

/** KB reviewer landing page: one compact row per rule record. Flagged items are opened from the record page. */
export default function ReviewQueueView() {
  const { user } = useAuth();
  const [version, setVersion] = useState(0);
  const items = useLoad(() => api.listReviewItems(), [version]);
  const records = useLoad(api.listRuleRecords);
  const [filter, setFilter] = useState<Filter>("review");
  const [showNotes, setShowNotes] = useState(false);

  // Notes (group "note") never block approval, so they stay out of the counts.
  const rows = useMemo(() => {
    const openBy = new Map<string, number>();
    const notesBy = new Map<string, number>();
    for (const i of items.data ?? []) {
      if (i.group === "note") notesBy.set(i.record_id, (notesBy.get(i.record_id) ?? 0) + 1);
      else if (i.status === "open") openBy.set(i.record_id, (openBy.get(i.record_id) ?? 0) + 1);
    }
    return (records.data ?? []).map((rec) => {
      const open = openBy.get(rec.record_id) ?? 0;
      const ready = rec.status === "draft" && (rec.review_summary ? rec.review_summary.can_approve : open === 0);
      return { rec, open, ready, notes: notesBy.get(rec.record_id) ?? 0 };
    });
  }, [items.data, records.data]);

  const toReview = rows.filter((r) => r.open > 0);
  const ready = rows.filter((r) => r.ready);
  const shown = (filter === "review" ? toReview : filter === "ready" ? ready : rows)
    .sort((a, b) => b.open - a.open || a.rec.drug.localeCompare(b.rec.drug));
  const loading = items.loading || records.loading;

  return (
    <>
      <Greeting name={user?.display_name ?? ""} line="">
        <Link href="/upload" className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white hover:bg-brand-dark">Upload a policy</Link>
      </Greeting>

      <div className="mb-5 grid grid-cols-1 gap-5 sm:grid-cols-3">
        <FilterTile active={filter === "review"} onClick={() => setFilter("review")}>
          <StatTile label="To review" value={loading ? "…" : toReview.length} unit="policies" icon={Inbox} tint="bg-peach" deep="text-peach-deep" />
        </FilterTile>
        <FilterTile active={filter === "ready"} onClick={() => setFilter("ready")}>
          <StatTile label="Ready to approve" value={loading ? "…" : ready.length} unit="policies" icon={ShieldCheck} tint="bg-lavender" deep="text-lavender-deep" delay={60} />
        </FilterTile>
        <FilterTile active={filter === "all"} onClick={() => setFilter("all")}>
          <StatTile label="Total rule records" value={loading ? "…" : rows.length} unit="policies" icon={ClipboardCheck} tint="bg-sky" deep="text-sky-deep" delay={120} />
        </FilterTile>
      </div>

      <div className="rise mb-4 flex justify-end" style={{ animationDelay: "120ms" }}>
        <label className="flex cursor-pointer items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)]">
          <input type="checkbox" checked={showNotes} onChange={(e) => setShowNotes(e.target.checked)} className="accent-brand" />
          Show notes and hidden items
        </label>
      </div>

      {(items.error || records.error) && (
        <LoadError message={(items.error || records.error) as string} onRetry={() => setVersion((v) => v + 1)} />
      )}
      {loading && <p className="card p-6 text-ink-soft">Loading…</p>}
      {!loading && shown.length === 0 && (
        <div className="card dotted p-10 text-center text-ink-soft">
          {filter === "review" ? "Nothing to review. Every flagged criterion has a decision." : "Nothing here."}
        </div>
      )}

      <ul className="grid gap-2.5">
        {shown.map(({ rec, open, ready: isReady, notes }) => (
          <RecordRow key={rec.record_id} rec={rec} open={open} ready={isReady} notes={showNotes ? notes : 0} />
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

function RecordRow({ rec, open, ready, notes }: { rec: RuleRecordSummary; open: number; ready: boolean; notes: number }) {
  const tint = rec.diseases.includes("asthma") ? "bg-sky text-sky-deep" : rec.diseases.includes("ra") ? "bg-peach text-peach-deep" : "bg-lavender text-lavender-deep";
  return (
    <li>
      <Link href={`/rule-records/${rec.record_id}`}
        className="card flex flex-wrap items-center gap-3 p-3.5 transition hover:shadow-[var(--shadow-lift)]">
        <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-2xl ${tint}`}><FileText size={18} /></span>
        <p className="min-w-0 flex-1 truncate font-bold">{rec.drug} · {rec.payer} · {rec.plan_type}</p>
        {notes > 0 && <span className="text-xs font-semibold text-ink-soft">+{notes} note{notes === 1 ? "" : "s"}</span>}
        {open > 0
          ? <span className="rounded-full bg-peach px-3 py-1 text-[11px] font-bold text-peach-deep">{open} to review</span>
          : ready
            ? <span className="rounded-full bg-mint px-3 py-1 text-[11px] font-bold text-mint-deep">Ready to approve</span>
            : <span className="rounded-full bg-canvas px-3 py-1 text-[11px] font-bold text-ink-soft">Nothing to review</span>}
      </Link>
    </li>
  );
}
