"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { CircleCheck, ClipboardCheck, FileText, Inbox, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { GROUP_PILL, checkPlain } from "@/lib/labels";
import type { ReviewItem, RuleRecordSummary } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { Greeting } from "../home/HomeView";
import { MiniBars, Sparkline, StatTile } from "@/components/ui";

const FILTERS = [
  { id: "open", label: "To review" },
  { id: "decided", label: "Decided" },
  { id: "all", label: "All" },
] as const;

/** KB reviewer landing page (SDS section 8): flagged criteria grouped by rule record. */
export default function ReviewQueueView() {
  const { user } = useAuth();
  const items = useLoad(() => api.listReviewItems());
  const records = useLoad(api.listRuleRecords);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["id"]>("open");
  const [demoOnly, setDemoOnly] = useState(false);

  const all = useMemo(() => items.data ?? [], [items.data]);
  const recs = useMemo(() => new Map((records.data ?? []).map((r) => [r.record_id, r])), [records.data]);
  const open = all.filter((i) => i.status === "open");
  const readyToApprove = (records.data ?? []).filter((r) => r.status === "draft" && (r.review_summary ? r.review_summary.can_approve
    : !open.some((i) => i.record_id === r.record_id)));

  const groups = useMemo(() => {
    const shown = all.filter((i) => (filter === "all" || i.status === filter) && (!demoOnly || i.in_scope));
    const by = new Map<string, ReviewItem[]>();
    for (const i of shown) by.set(i.record_id, [...(by.get(i.record_id) ?? []), i]);
    return [...by.entries()]
      .map(([id, list]) => ({ rec: recs.get(id), id, list }))
      .sort((a, b) => Number(b.rec?.has_patients ?? 0) - Number(a.rec?.has_patients ?? 0) || b.list.length - a.list.length);
  }, [all, filter, demoOnly, recs]);

  return (
    <>
      <Greeting name={user?.display_name ?? ""} line={items.data
        ? <><b className="text-ink">{open.length} flagged criteria</b> are waiting for a decision</>
        : "Loading your review queue…"}>
        <Link href="/upload" className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white hover:bg-brand-dark">Upload a policy</Link>
      </Greeting>

      <div className="mb-5 grid grid-cols-2 gap-5 xl:grid-cols-4">
        <StatTile label="To review" value={open.length} unit="criteria" icon={Inbox} tint="bg-peach" deep="text-peach-deep">
          <MiniBars values={[9, 8, 8, 7, 6, 5, 4, Math.max(1, open.length / 30)]} color="#e2552f" />
        </StatTile>
        <StatTile label="Decided" value={all.length - open.length} unit={`of ${all.length}`} icon={CircleCheck} tint="bg-mint" deep="text-mint-deep" delay={60}>
          <div className="h-10 pt-3">
            <div className="h-3 overflow-hidden rounded-full bg-mint">
              <div className="h-full rounded-full bg-mint-deep transition-all" style={{ width: `${all.length ? ((all.length - open.length) / all.length) * 100 : 0}%` }} />
            </div>
          </div>
        </StatTile>
        <StatTile label="Ready to approve" value={readyToApprove.length} unit="records" icon={ShieldCheck} tint="bg-lavender" deep="text-lavender-deep" delay={120}>
          <Sparkline points={[0, 0, 1, 1, 2, 2, 3, readyToApprove.length + 3]} color="#5b4bdb" />
        </StatTile>
        <StatTile label="Rule records" value={records.data?.length ?? "…"} unit={`${(records.data ?? []).filter((r) => r.status === "active").length} active`} icon={ClipboardCheck} tint="bg-sky" deep="text-sky-deep" delay={180}>
          <MiniBars values={[3, 6, 8, 10, 12, 15, 17, 18]} color="#2b78c5" />
        </StatTile>
      </div>

      <div className="rise mb-5 flex flex-wrap items-center gap-2" style={{ animationDelay: "120ms" }}>
        {FILTERS.map((f) => (
          <button key={f.id} onClick={() => setFilter(f.id)}
            className={`rounded-full px-4 py-2 text-sm font-semibold transition ${filter === f.id ? "bg-ink text-white shadow-md" : "bg-white text-ink-soft shadow-[var(--shadow-soft)] hover:text-ink"}`}>
            {f.label}
          </button>
        ))}
        <label className="ml-auto flex cursor-pointer items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)]">
          <input type="checkbox" checked={demoOnly} onChange={(e) => setDemoOnly(e.target.checked)} className="accent-brand" />
          Only criteria our RA and asthma patients use
        </label>
      </div>

      {items.error && <p className="card p-6 text-peach-deep">{items.error}</p>}
      {items.loading && <p className="card p-6 text-ink-soft">Loading…</p>}
      {items.data && groups.length === 0 && (
        <div className="card dotted p-10 text-center text-ink-soft">Nothing here. {filter === "open" && "Every flagged criterion has a decision."}</div>
      )}

      <div className="grid gap-5">
        {groups.map(({ rec, id, list }, gi) => <RecordGroup key={id} rec={rec} id={id} list={list} delay={160 + gi * 40} />)}
      </div>
    </>
  );
}

const PREVIEW = 3;

function RecordGroup({ rec, id, list, delay }: { rec?: RuleRecordSummary; id: string; list: ReviewItem[]; delay: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? list : list.slice(0, PREVIEW);
  return (
    <section className="card rise p-6" style={{ animationDelay: `${delay}ms` }}>
      <RecordHeader rec={rec} id={id} count={list.length} />
      <ul className="mt-4 grid gap-2.5">
        {shown.map((i) => <ItemRow key={i.item_id} i={i} />)}
      </ul>
      {list.length > PREVIEW && (
        <button onClick={() => setAll(!all)} className="mt-3 w-full rounded-2xl bg-canvas py-2.5 text-xs font-bold text-ink-soft hover:text-ink">
          {all ? "Show fewer" : `Show all ${list.length}`}
        </button>
      )}
    </section>
  );
}

function RecordHeader({ rec, id, count }: { rec?: RuleRecordSummary; id: string; count: number }) {
  const tint = rec?.diseases.includes("asthma") ? "bg-sky text-sky-deep" : rec?.diseases.includes("ra") ? "bg-peach text-peach-deep" : "bg-lavender text-lavender-deep";
  return (
    <div className="flex flex-wrap items-center gap-3">
      <span className={`grid h-11 w-11 place-items-center rounded-2xl ${tint}`}><FileText size={20} /></span>
      <div className="min-w-0 flex-1">
        <p className="font-extrabold">{rec ? `${rec.drug} · ${rec.payer} · ${rec.plan_type}` : id}</p>
        <p className="text-xs text-ink-soft">{count} item{count === 1 ? "" : "s"}{rec?.has_patients && " · used by demo patients"}</p>
      </div>
      <Link href={`/rule-records/${id}`} className="rounded-full bg-canvas px-4 py-2 text-xs font-bold hover:bg-ink hover:text-white">Open record</Link>
    </div>
  );
}

const DECISION_PILL = {
  approve: "bg-mint text-mint-deep", correct: "bg-lavender text-lavender-deep", reject: "bg-peach text-peach-deep",
};

function ItemRow({ i }: { i: ReviewItem }) {
  return (
    <li>
      <Link href={`/review/${i.item_id}`}
        className="flex flex-wrap items-start gap-3 rounded-2xl bg-white p-3.5 ring-1 ring-line transition hover:shadow-[var(--shadow-soft)] hover:ring-brand/40">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold leading-snug">{i.text}</p>
          <div className="mt-2 flex flex-wrap gap-1.5 text-[11px] font-semibold">
            <span className="rounded-full bg-lavender px-2 py-0.5 text-lavender-deep">{checkPlain(i.check)}</span>
            {i.group && <span className={`rounded-full px-2 py-0.5 ${GROUP_PILL[i.group].cls}`}>{GROUP_PILL[i.group].label}</span>}
            {(i.plain_reasons?.map((p) => p.text) ?? i.reasons).map((r) => <span key={r} className="rounded-full bg-canvas px-2 py-0.5 text-ink-soft">{r}</span>)}
            <span className="rounded-full bg-canvas px-2 py-0.5 text-ink-soft">
              {i.source.section ?? "No section"}{i.source.page != null ? ` · p. ${i.source.page}` : ""}
            </span>
          </div>
        </div>
        {i.decision
          ? <span className={`rounded-full px-3 py-1 text-[11px] font-bold capitalize ${DECISION_PILL[i.decision.decision]}`}>{i.decision.decision === "correct" ? "Corrected" : i.decision.decision === "approve" ? "Approved" : "Rejected"}</span>
          : <span className="rounded-full bg-ink px-3 py-1 text-[11px] font-bold text-white">Review</span>}
      </Link>
    </li>
  );
}
