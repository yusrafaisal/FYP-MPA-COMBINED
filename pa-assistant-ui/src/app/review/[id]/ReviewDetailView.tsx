"use client";

import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowRight, BookOpen, CircleCheck, CircleX, ExternalLink, LoaderCircle, PenLine, SendHorizontal } from "lucide-react";
import { api } from "@/lib/api";
import { GROUP_PILL, checkPlain, fmtDate, phaseLabel } from "@/lib/labels";
import type { ReviewChatMessage, ReviewDecision, ReviewItem } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

/** SDS "Review detail": one flagged criterion beside its policy source; approve, correct (by chatting with the AI) or reject. */
export default function ReviewDetailView() {
  const { id } = useParams<{ id: string }>();
  const [version, setVersion] = useState(0);
  const all = useLoad(() => api.listReviewItems(), [version]);
  const item = all.data?.find((i) => i.item_id === id);

  if (all.error) return <p className="card p-8 text-peach-deep">{all.error}</p>;
  if (!all.data) return <p className="card p-8 text-ink-soft">Loading…</p>;
  if (!item) return <p className="card p-8 text-ink-soft">No review item with that id.</p>;

  const sameRecordOpen = all.data.filter((i) => i.record_id === item.record_id && i.status === "open" && i.item_id !== id);
  const openHere = all.data.filter((i) => i.record_id === item.record_id && (i.status === "open" || i.item_id === id));
  const next = openHere[(openHere.findIndex((i) => i.item_id === id) + 1) % openHere.length] ?? all.data.find((i) => i.status === "open" && i.item_id !== id);
  const pdf = api.policyPdfUrl(item.record_id, item.pdf_url);
  const pdfAtPage = pdf ? `${pdf}#page=${item.source.page ?? 1}` : null;

  return (
    <>
      <div className="rise mb-5 flex flex-wrap items-center justify-end gap-3">
        <p className="text-sm text-ink-soft">
          {sameRecordOpen.length} more to review in {item.drug} · {item.payer}
        </p>
      </div>

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="grid min-w-0 gap-5">
          <section className="card rise min-w-0 p-6">
            <p className="text-xs font-bold uppercase tracking-wider text-ink-soft">{item.drug} · {item.payer} · {item.indication_name}</p>
            <p className="mt-1 text-xs text-ink-soft">{item.tier ? `${item.tier.replace(/_/g, " ")} · ${phaseLabel(item.phase).toLowerCase()}` : "whole condition"}</p>
            <h1 className="mt-4 break-words text-2xl font-extrabold leading-snug tracking-tight">{item.text}</h1>
            <div className="mt-4 flex flex-wrap gap-2">
              {item.group && <span className={`rounded-full px-3 py-1 text-xs font-bold ${GROUP_PILL[item.group].cls}`}>{GROUP_PILL[item.group].label}</span>}
              {!item.plain_reasons && item.reasons.map((r) => (
                <span key={r} className="rounded-full bg-butter px-3 py-1 text-xs font-bold text-butter-deep">Flagged: {r}</span>
              ))}
            </div>
            {item.plain_reasons && (
              <ul className="mt-3 grid gap-2">
                {item.plain_reasons.map((p, n) => <ReasonRow key={n} p={p} />)}
              </ul>
            )}
          </section>

          <section className="card rise min-w-0 p-6" style={{ animationDelay: "60ms" }}>
            <h2 className="text-lg font-bold">How the script read it</h2>
            <p className="mb-4 text-xs text-ink-soft">The check the matcher will run for this line. Correct it if it&apos;s wrong.</p>
            <div className="rounded-2xl bg-lavender p-4">
              <span className="break-words text-sm font-semibold">{checkPlain(item.check)}</span>
            </div>
            <TechDetails params={item.params} notes={item.notes} />
          </section>

          <Decide item={item} onSaved={() => setVersion((v) => v + 1)} next={next} />
        </div>

        <section className="card rise overflow-hidden xl:sticky xl:top-5" style={{ animationDelay: "120ms" }}>
          <div className="flex flex-wrap items-center gap-3 p-6 pb-4">
            <span className="grid h-11 w-11 place-items-center rounded-2xl bg-sky text-sky-deep"><BookOpen size={20} /></span>
            <div className="min-w-0 flex-1">
              <h2 className="text-lg font-bold">Policy source</h2>
              <p className="text-sm text-ink-soft">
                {item.source.section ?? "Section not recorded"}
                {item.source.page != null ? ` · page ${item.source.page}` : " · page not recorded"}
              </p>
            </div>
            {pdfAtPage && (
              <a href={pdfAtPage} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 text-xs font-bold text-white">
                Open PDF <ExternalLink size={13} />
              </a>
            )}
          </div>
          {pdfAtPage
            ? <iframe key={pdfAtPage} src={pdfAtPage} title="Policy PDF" className="h-[70vh] w-full border-t border-line bg-canvas" />
            : <p className="border-t border-line p-6 text-sm text-ink-soft">No PDF stored for this record.</p>}
          {item.source.page == null && pdfAtPage && (
            <p className="border-t border-line bg-butter px-6 py-3 text-xs font-semibold text-butter-deep">
              This record didn&apos;t store a page for this criterion, so the PDF opens at page 1. Find the section named above.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

type PlainReason = NonNullable<ReviewItem["plain_reasons"]>[number];

/** One AI reason; the longer "Details" text is behind a toggle. */
function ReasonRow({ p }: { p: PlainReason }) {
  const [open, setOpen] = useState(false);
  const more = p.detail && p.detail !== p.text;
  return (
    <li className={`rounded-2xl px-3 py-2 text-sm ${GROUP_PILL[p.group].cls}`}>
      {p.text}
      {more && (
        <button onClick={() => setOpen(!open)} className="ml-2 text-xs font-semibold underline">{open ? "Hide details" : "Show details"}</button>
      )}
      {more && open && <span className="mt-1 block text-xs opacity-80">{p.detail}</span>}
    </li>
  );
}

/** Raw check settings and extra notes, hidden unless asked for. */
function TechDetails({ params, notes }: { params: Record<string, unknown> | null; notes: string[] }) {
  const [open, setOpen] = useState(false);
  const has = notes.length > 0 || Object.values(params ?? {}).some((v) => v !== null && !(Array.isArray(v) && !v.length));
  if (!has) return null;
  return (
    <div className="mt-3">
      <button onClick={() => setOpen(!open)} className="text-xs font-semibold text-ink-soft underline">{open ? "Hide technical details" : "Show technical details"}</button>
      {open && (
        <>
          <Params params={params} />
          {notes.length > 0 && (
            <ul className="mt-4 space-y-1.5 text-xs text-ink-soft">
              {notes.map((n) => <li key={n} className="rounded-xl bg-canvas px-3 py-2">{n}</li>)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function Params({ params }: { params: Record<string, unknown> | null }) {
  const entries = Object.entries(params ?? {}).filter(([, v]) => v !== null && !(Array.isArray(v) && !v.length));
  if (!entries.length) return null;
  return (
    <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-semibold text-ink-soft">{k.replace(/_/g, " ")}</dt>
          <dd className="min-w-0 break-all font-mono">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

const OPTIONS: { id: ReviewDecision; label: string; icon: typeof CircleCheck; on: string; help: string }[] = [
  { id: "approve", label: "Approve", icon: CircleCheck, on: "bg-mint-deep text-white", help: "The criterion and its check are right." },
  { id: "correct", label: "Correct", icon: PenLine, on: "bg-brand text-white", help: "Tell the AI what is wrong. It fixes the line, or asks you a question first." },
  { id: "reject", label: "Reject", icon: CircleX, on: "bg-peach-deep text-white", help: "This line shouldn't be in the record." },
];

function Decide({ item, onSaved, next }: { item: ReviewItem; onSaved: () => void; next?: ReviewItem }) {
  const router = useRouter();
  const [choice, setChoice] = useState<ReviewDecision | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    if (!choice) return;
    setBusy(true);
    setError("");
    try {
      await api.decideReviewItem(item.item_id, { decision: choice, note });
      setChoice(null);
      setNote("");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save.");
    } finally {
      setBusy(false);
    }
  }

  const d = item.decision;
  return (
    <section className="card rise min-w-0 p-6" style={{ animationDelay: "90ms" }}>
      <h2 className="text-lg font-bold">Your decision</h2>
      {d && !choice && (
        <div className="mt-3 rounded-2xl bg-canvas p-4 text-sm">
          <p className="font-bold capitalize">{d.decision === "correct" ? `Corrected to "${d.corrected_check}"` : `${d.decision}d`}</p>
          {d.note && <p className="mt-1 text-ink-soft">&ldquo;{d.note}&rdquo;</p>}
          {d.decision === "correct" && <Params params={d.corrected_params ?? null} />}
          <p className="mt-2 text-xs text-ink-soft">By {d.reviewer} on {fmtDate(d.decided_at)} {d.decided_at.slice(11, 16)} UTC</p>
        </div>
      )}

      <div className="mt-4 grid grid-cols-3 gap-2">
        {OPTIONS.map((o) => (
          <button key={o.id} onClick={() => setChoice(o.id)}
            className={`flex flex-col items-center gap-1.5 rounded-2xl p-3 text-sm font-bold transition ${choice === o.id ? o.on : "bg-canvas hover:bg-line"}`}>
            <o.icon size={20} /> {o.label}
          </button>
        ))}
      </div>
      {choice && <p className="mt-2 text-xs text-ink-soft">{OPTIONS.find((o) => o.id === choice)!.help}</p>}

      {choice === "correct" && <CorrectChat item={item} onSaved={() => { setChoice(null); onSaved(); }} />}
      {choice && choice !== "correct" && (
        <label className="mt-4 block text-sm font-semibold">
          Note {choice === "approve" ? <span className="font-normal text-ink-soft">(optional)</span> : <span className="font-normal text-peach-deep">(required)</span>}
          <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder="Why, in one sentence"
            className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm font-normal outline-none focus:ring-2 focus:ring-brand" />
        </label>
      )}
      {error && <p className="mt-3 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{error}</p>}

      <div className="mt-5 flex flex-wrap gap-2">
        {choice && choice !== "correct" && (
          <button onClick={save} disabled={busy} className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white disabled:opacity-50">
            {busy ? "Saving…" : d ? "Change decision" : "Save decision"}
          </button>
        )}
        {next && (
          <button onClick={() => router.push(`/review/${next.item_id}`)}
            className="ml-auto inline-flex items-center gap-2 rounded-full bg-white px-5 py-3 text-sm font-bold ring-1 ring-line hover:bg-ink hover:text-white">
            Next item <ArrowRight size={16} />
          </button>
        )}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- the conversational Correct
/** Chat with the AI about this one line: the reviewer says what is wrong, the AI fixes it or asks a question.
 *  A proposed fix only becomes the decision when the reviewer presses Apply. */
function CorrectChat({ item, onSaved }: { item: ReviewItem; onSaved: () => void }) {
  const loaded = useLoad(() => api.getReviewChat(item.item_id), [item.item_id]);
  const [local, setLocal] = useState<ReviewChatMessage[] | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"" | "send" | "apply">("");
  const [error, setError] = useState("");
  const msgs = local ?? loaded.data ?? [];

  async function send() {
    const t = text.trim();
    if (!t || busy) return;
    setBusy("send");
    setError("");
    setLocal([...msgs, { id: -1, role: "user", author: "you", text: t, at: "", proposal: null }]);
    setText("");
    try {
      setLocal(await api.sendReviewChat(item.item_id, t));
    } catch (e) {
      setLocal(msgs);
      setText(t);
      setError(e instanceof Error ? e.message : "Couldn't reach the AI.");
    } finally {
      setBusy("");
    }
  }

  async function apply(id: number) {
    setBusy("apply");
    setError("");
    try {
      setLocal(await api.applyReviewChat(item.item_id, id));
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save.");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="mt-4 min-w-0 rounded-2xl bg-canvas p-3">
      <div className="grid gap-2">
        {msgs.length === 0 && !loaded.error && (
          <p className="px-2 py-3 text-sm text-ink-soft">Say what is wrong with this line and what it should say. The AI will fix it, or ask you a question if it isn&apos;t sure.</p>
        )}
        {loaded.error && <p className="px-2 py-3 text-sm text-peach-deep">{loaded.error}</p>}
        {msgs.map((m) => (
          <div key={m.id} className={m.role === "user" ? "ml-8" : "mr-8"}>
            <div className={`whitespace-pre-wrap break-words rounded-2xl px-4 py-2.5 text-sm ${m.role === "user" ? "bg-ink text-white" : "bg-white"}`}>{m.text}</div>
            {m.proposal && (
              <div className="mt-1.5 break-words rounded-2xl bg-white p-3 text-sm ring-1 ring-line">
                <p className="text-xs font-bold uppercase tracking-wider text-ink-soft">Before</p>
                <p className="mb-2">{m.proposal.before.plain}</p>
                <p className="text-xs font-bold uppercase tracking-wider text-mint-deep">After</p>
                <p>{m.proposal.after.plain}</p>
                {m.proposal.override && <p className="mt-2 text-xs font-semibold text-butter-deep">Your decision: this isn&apos;t stated in the policy. It will be saved that way.</p>}
                {m.proposal.state === "applied" && <p className="mt-2 text-xs font-bold text-mint-deep">Applied as your correction.</p>}
                {m.proposal.state === "superseded" && <p className="mt-2 text-xs text-ink-soft">Replaced by a newer answer.</p>}
                {m.proposal.can_apply && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <button onClick={() => apply(m.id)} disabled={!!busy} className="rounded-full bg-mint-deep px-4 py-2 text-xs font-bold text-white disabled:opacity-50">
                      {busy === "apply" ? "Saving…" : "Apply this correction"}
                    </button>
                    <span className="text-xs text-ink-soft">or keep typing to change it</span>
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
        {busy === "send" && (
          <p className="mr-8 flex items-center gap-2 px-2 text-sm text-ink-soft"><LoaderCircle size={16} className="animate-spin" /> The AI is working on it. This can take up to a minute.</p>
        )}
      </div>
      {error && <p className="mt-2 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{error}</p>}
      <div className="mt-3 flex items-end gap-2">
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} disabled={busy === "send"}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(); } }}
          placeholder="e.g. This should need at least 3 months of methotrexate"
          className="min-h-[48px] flex-1 rounded-2xl bg-white px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-brand" />
        <button onClick={send} disabled={!text.trim() || !!busy} aria-label="Send"
          className="grid h-12 w-12 place-items-center rounded-full bg-ink text-white disabled:opacity-40"><SendHorizontal size={18} /></button>
      </div>
    </div>
  );
}
