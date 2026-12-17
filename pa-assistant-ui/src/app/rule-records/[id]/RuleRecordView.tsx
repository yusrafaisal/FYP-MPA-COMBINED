"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ArrowLeft, BookOpen, CircleCheck, ExternalLink, Flag, Lock, PenLine, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { GROUP_PILL, checkPlain, fmtDate } from "@/lib/labels";
import type { RecordCriterion, RecordGroup, ReviewItem, RuleRecordDetail } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

/** Rule record viewer. KB reviewers can approve; clinic staff read only (SDS 4.5). */
export default function RuleRecordView() {
  const { id } = useParams<{ id: string }>();
  const { user } = useAuth();
  const isKb = user?.role === "kb_reviewer";
  const [version, setVersion] = useState(0);
  const rec = useLoad(() => api.getRuleRecord(id), [id, version]);
  const items = useLoad(async () => (isKb ? api.listReviewItems({ record_id: id }) : []), [id, isKb, version]);

  if (rec.error) return <p className="card p-8 text-peach-deep">{rec.error}</p>;
  if (!rec.data) return <p className="card p-8 text-ink-soft">Loading record…</p>;
  return <Record r={rec.data} items={items.data ?? []} isKb={isKb} onChange={() => setVersion((v) => v + 1)} />;
}

function Record({ r, items, isKb, onChange }: { r: RuleRecordDetail; items: ReviewItem[]; isKb: boolean; onChange: () => void }) {
  const inds = useMemo(() => [...r.indications].sort((a, b) =>
    Number(b.criteria_sets.some((c) => c.in_scope)) - Number(a.criteria_sets.some((c) => c.in_scope))), [r]);
  const [tab, setTab] = useState(inds[0]?.indication_id);
  const ind = inds.find((i) => i.indication_id === tab) ?? inds[0];
  const itemByKey = new Map(items.map((i) => [i.key + "|" + i.text, i]));
  const pdf = api.policyPdfUrl(r.record_id, r.pdf_url);

  return (
    <>
      <div className="rise mb-5">
        <Link href={isKb ? "/review" : "/rule-records"} className="inline-flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
          <ArrowLeft size={16} /> {isKb ? "Review queue" : "Rule records"}
        </Link>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
        <section className="rise relative overflow-hidden rounded-[var(--radius-card)] bg-gradient-to-br from-[#e6e0ff] via-[#f3f0ff] to-white p-7 shadow-[var(--shadow-soft)]">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-3 py-1 text-xs font-bold ${r.status === "active" ? "bg-mint-deep text-white" : "bg-ink text-white"}`}>
              {r.status === "active" ? "Active" : "Draft"}
            </span>
            {r.version != null && <span className="rounded-full bg-white/80 px-3 py-1 text-xs font-semibold">Version {r.version}</span>}
            {r.policy.policy_number && r.policy.policy_number.toUpperCase() !== "UNKNOWN" && <span className="rounded-full bg-white/80 px-3 py-1 text-xs font-semibold">Policy {r.policy.policy_number}</span>}
            {r.policy.effective_date && <span className="rounded-full bg-white/80 px-3 py-1 text-xs font-semibold">Effective {fmtDate(r.policy.effective_date)}</span>}
          </div>
          <h1 className="mt-4 text-4xl font-extrabold tracking-tight">{r.drug}</h1>
          <p className="mt-1 text-lg text-ink-soft">{r.payer} · {r.plan_type} · {r.indications.length} indications</p>
          {r.status === "active" && r.approved_by && (
            <p className="mt-3 text-sm font-semibold text-mint-deep">Approved by {r.approved_by} on {fmtDate(r.approved_at)}</p>
          )}
          {r.review && (
            <p className="mt-1 text-sm text-ink-soft">
              Made from <Link href={`/rule-records/${r.review.based_on}`} className="font-semibold underline">{r.review.based_on}</Link> with the reviewer&apos;s corrections applied (tagged below).
            </p>
          )}
          {pdf && (
            <a href={pdf} target="_blank" rel="noreferrer" className="mt-5 inline-flex items-center gap-2 rounded-full bg-ink px-5 py-3 text-sm font-bold text-white">
              <BookOpen size={16} /> Open the payer PDF <ExternalLink size={14} />
            </a>
          )}
        </section>
        {isKb ? <ApprovePanel r={r} items={items} onChange={onChange} />
          : (
            <aside className="card rise flex flex-col justify-center p-6 text-center">
              <span className="mx-auto grid h-14 w-14 place-items-center rounded-3xl bg-canvas text-ink-soft"><Lock size={24} /></span>
              <p className="mt-3 font-bold">Read only</p>
              <p className="mt-1 text-sm text-ink-soft">KB reviewers check and approve rule records.</p>
            </aside>
          )}
      </div>

      <div className="rise my-5 flex gap-2 overflow-x-auto pb-1" style={{ animationDelay: "80ms" }}>
        {inds.map((i) => (
          <button key={i.indication_id} onClick={() => setTab(i.indication_id)}
            className={`whitespace-nowrap rounded-full px-4 py-2 text-sm font-semibold transition ${i.indication_id === ind?.indication_id ? "bg-ink text-white shadow-md" : "bg-white text-ink-soft shadow-[var(--shadow-soft)] hover:text-ink"}`}>
            {i.indication_name}{i.criteria_sets.some((c) => c.in_scope) && " ★"}
          </button>
        ))}
      </div>

      {ind && (
        <div className="grid gap-5 xl:grid-cols-2">
          {ind.criteria_sets.map((cs) => (
            <section key={cs.tier + cs.therapy_phase} className="card rise min-w-0 p-6" style={{ animationDelay: "120ms" }}>
              <div className="mb-4 flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-bold">{cs.therapy_phase === "initial" ? "First request" : "Renewal"}</h2>
                <span className="rounded-full bg-canvas px-2.5 py-0.5 text-xs font-semibold text-ink-soft">{cs.tier.replace(/_/g, " ")}</span>
                {cs.in_scope && <span className="rounded-full bg-mint px-2.5 py-0.5 text-xs font-bold text-mint-deep">★ used by demo patients</span>}
              </div>
              <Group g={cs.root} itemByKey={itemByKey} pdf={pdf} isKb={isKb} depth={0} />
            </section>
          ))}
        </div>
      )}
    </>
  );
}

function ApprovePanel({ r, items, onChange }: { r: RuleRecordDetail; items: ReviewItem[]; onChange: () => void }) {
  const router = useRouter();
  const corrections = items.filter((i) => i.decision?.decision === "correct").length;
  // notes (blocking === false) don't hold up approval; a rejected item blocks it for good
  const open = items.filter((i) => i.status === "open" && i.blocking !== false);
  const decided = items.filter((i) => i.status === "decided").length;
  const rejected = items.filter((i) => i.decision?.decision === "reject").length;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function approve() {
    setBusy(true);
    setError("");
    try {
      const res = await api.approveRuleRecord(r.record_id);
      if (res.record_id !== r.record_id) router.push(`/rule-records/${res.record_id}`);   // corrections made a new version
      else onChange();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't approve.");
    } finally { setBusy(false); }
  }
  return (
    <aside className="card rise flex flex-col p-6" style={{ animationDelay: "60ms" }}>
      <h2 className="text-lg font-bold">Approve this record</h2>
      <p className="mt-1 text-xs text-ink-soft">Approving makes it Active, so the matcher may use it. Every flagged item needs a decision first.</p>
      <div className="my-5">
        <div className="flex items-baseline justify-between text-sm">
          <span className="font-semibold">Flagged items decided</span>
          <span className="font-extrabold">{decided}/{items.length}</span>
        </div>
        <div className="mt-2 h-3 overflow-hidden rounded-full bg-canvas">
          <div className="h-full rounded-full bg-gradient-to-r from-brand to-mint-deep transition-all" style={{ width: `${items.length ? (decided / items.length) * 100 : 100}%` }} />
        </div>
        {r.review_summary && <p className="mt-2 text-xs font-semibold text-ink-soft">{r.review_summary.summary_text}</p>}
      </div>
      {error && <p className="mb-3 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{error}</p>}
      {r.approved_into ? (
        <Link href={`/rule-records/${r.approved_into}`} className="mt-auto flex items-center gap-2 rounded-2xl bg-mint p-4 text-sm font-bold text-mint-deep">
          <ShieldCheck size={18} /> Approved with corrections as {r.approved_into} →
        </Link>
      ) : r.status === "active" && !corrections ? (
        <p className="mt-auto flex items-center gap-2 rounded-2xl bg-mint p-4 text-sm font-bold text-mint-deep"><ShieldCheck size={18} /> Active</p>
      ) : rejected ? (
        <p className="mt-auto rounded-2xl bg-peach p-4 text-sm font-bold text-peach-deep">
          {rejected} item{rejected === 1 ? " was" : "s were"} rejected, so this version can&apos;t be approved. Upload the policy again.
        </p>
      ) : open.length ? (
        <Link href={`/review/${open[0].item_id}`} className="mt-auto rounded-full bg-ink px-5 py-3 text-center text-sm font-bold text-white">
          Review {open.length} open item{open.length === 1 ? "" : "s"}
        </Link>
      ) : (
        <button onClick={approve} disabled={busy} className="mt-auto inline-flex items-center justify-center gap-2 rounded-full bg-mint-deep px-5 py-3 text-sm font-bold text-white disabled:opacity-50">
          <CircleCheck size={16} /> {busy ? "Approving…" : corrections ? `Approve with ${corrections} correction${corrections === 1 ? "" : "s"} (new version)` : "Approve record"}
        </button>
      )}
    </aside>
  );
}

function Group({ g, itemByKey, pdf, isKb, depth }: {
  g: RecordGroup; itemByKey: Map<string, ReviewItem>; pdf: string | null; isKb: boolean; depth: number;
}) {
  return (
    <div className={depth ? "rounded-3xl bg-canvas/70 p-3" : ""}>
      <div className="mb-2.5 flex flex-wrap items-center gap-2">
        <span className={`rounded-full px-3 py-1 text-[11px] font-extrabold uppercase tracking-wider text-white ${g.operator === "ALL" ? "bg-ink" : "bg-brand"}`}>
          {g.operator === "ALL" ? "All of these" : "Any one of these"}
        </span>
        {g.label && <span className="text-sm font-bold">{g.label.replace(/^split by hand: /, "")}</span>}
      </div>
      <div className="space-y-2 border-l-[3px] border-line pl-3">
        {g.children.map((c, i) => c.node_type === "group"
          ? <Group key={i} g={c} itemByKey={itemByKey} pdf={pdf} isKb={isKb} depth={depth + 1} />
          : <Crit key={i} c={c} item={itemByKey.get(c.key + "|" + c.text)} pdf={pdf} isKb={isKb} />)}
      </div>
    </div>
  );
}

function Crit({ c, item, pdf, isKb }: { c: RecordCriterion; item?: ReviewItem; pdf: string | null; isKb: boolean }) {
  return (
    <div className="rounded-2xl bg-white p-3.5 ring-1 ring-line">
      <p className="text-sm font-semibold leading-snug">{c.text}</p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] font-semibold">
        <span className="rounded-full bg-lavender px-2 py-0.5 text-lavender-deep">{checkPlain(c.check)}</span>
        {c.source.section && (
          pdf && c.source.page != null
            ? <a href={`${pdf}#page=${c.source.page}`} target="_blank" rel="noreferrer" className="rounded-full bg-sky px-2 py-0.5 text-sky-deep hover:underline">{c.source.section} · p. {c.source.page} ↗</a>
            : <span className="rounded-full bg-canvas px-2 py-0.5 text-ink-soft">{c.source.section}</span>
        )}
        {c.needs_review && isKb && item && (
          <Link href={`/review/${item.item_id}`}
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 ${item.status === "open" ? GROUP_PILL[c.review_group ?? "needs_decision"].cls : item.decision?.decision === "reject" ? "bg-peach text-peach-deep" : "bg-mint text-mint-deep"}`}>
            <Flag size={11} /> {item.status === "open" ? GROUP_PILL[c.review_group ?? "needs_decision"].label : item.decision?.decision === "reject" ? "Rejected" : "Reviewed"}
          </Link>
        )}
        {c.corrected && (
          <span title={`${c.corrected.note} (from ${c.corrected.from_record})`} className="inline-flex items-center gap-1 rounded-full bg-brand/15 px-2 py-0.5 text-brand">
            <PenLine size={11} /> Corrected by {c.corrected.by}: {checkPlain(c.corrected.from_check)} → {checkPlain(c.check)}
          </span>
        )}
        {c.needs_review && !isKb && <span className="inline-flex items-center gap-1 rounded-full bg-butter px-2 py-0.5 text-butter-deep"><Flag size={11} /> Flagged</span>}
      </div>
    </div>
  );
}