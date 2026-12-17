"use client";

import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowRight, BookOpen, CircleCheck, CircleX, ExternalLink, PenLine } from "lucide-react";
import { api } from "@/lib/api";
import { CHECK_TYPES, CORRECTABLE, GROUP_PILL, checkPlain, fmtDate, phaseLabel } from "@/lib/labels";
import type { ReviewDecision, ReviewItem } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

/** SDS "Review detail": one flagged criterion beside its policy source; approve, correct or reject. */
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

      <div className="grid items-start gap-5 xl:grid-cols-[1fr_1fr]">
        <div className="grid gap-5">
          <section className="card rise p-6">
            <p className="text-xs font-bold uppercase tracking-wider text-ink-soft">{item.drug} · {item.payer} · {item.indication_name}</p>
            <p className="mt-1 text-xs text-ink-soft">{item.tier ? `${item.tier.replace(/_/g, " ")} · ${phaseLabel(item.phase).toLowerCase()}` : "whole condition"}</p>
            <h1 className="mt-4 text-2xl font-extrabold leading-snug tracking-tight">{item.text}</h1>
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

          <section className="card rise p-6" style={{ animationDelay: "60ms" }}>
            <h2 className="text-lg font-bold">How the script read it</h2>
            <p className="mb-4 text-xs text-ink-soft">The check the matcher will run for this line. Correct it if it&apos;s wrong.</p>
            <div className="rounded-2xl bg-lavender p-4">
              <span className="text-sm font-semibold">{checkPlain(item.check)}</span>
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
    <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-semibold text-ink-soft">{k.replace(/_/g, " ")}</dt>
          <dd className="break-words font-mono">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

const OPTIONS: { id: ReviewDecision; label: string; icon: typeof CircleCheck; on: string; help: string }[] = [
  { id: "approve", label: "Approve", icon: CircleCheck, on: "bg-mint-deep text-white", help: "The criterion and its check are right." },
  { id: "correct", label: "Correct", icon: PenLine, on: "bg-brand text-white", help: "The check is wrong. Pick the right type and fill in its details." },
  { id: "reject", label: "Reject", icon: CircleX, on: "bg-peach-deep text-white", help: "This line shouldn't be in the record." },
];

function Decide({ item, onSaved, next }: { item: ReviewItem; onSaved: () => void; next?: ReviewItem }) {
  const router = useRouter();
  const [choice, setChoice] = useState<ReviewDecision | null>(null);
  const [check, setCheck] = useState<string>((CORRECTABLE as readonly string[]).includes(item.check) ? item.check : "attestation");
  const [details, setDetails] = useState<Details>(() => detailsFrom(item.params));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    if (!choice) return;
    setBusy(true);
    setError("");
    try {
      await api.decideReviewItem(item.item_id, {
        decision: choice, note,
        corrected_check: choice === "correct" ? check : null,
        corrected_details: choice === "correct" ? detailsFor(check, details) : null,
      });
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
    <section className="card rise p-6" style={{ animationDelay: "90ms" }}>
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

      {choice === "correct" && (
        <label className="mt-4 block text-sm font-semibold">
          Correct check type
          <select value={check} onChange={(e) => setCheck(e.target.value)}
            className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-brand">
            {CHECK_TYPES.filter((c) => (CORRECTABLE as readonly string[]).includes(c.id)).map((c) => <option key={c.id} value={c.id}>{c.plain}</option>)}
          </select>
          <span className="mt-1 block text-xs font-normal text-ink-soft">Other types can&apos;t be corrected here yet. Approve them and staff handle them at request time.</span>
        </label>
      )}
      {choice === "correct" && <DetailFields check={check} d={details} set={setDetails} />}
      {choice && (
        <label className="mt-4 block text-sm font-semibold">
          Note {choice === "approve" ? <span className="font-normal text-ink-soft">(optional)</span> : <span className="font-normal text-peach-deep">(required)</span>}
          <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder="Why, in one sentence"
            className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm font-normal outline-none focus:ring-2 focus:ring-brand" />
        </label>
      )}
      {error && <p className="mt-3 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{error}</p>}

      <div className="mt-5 flex flex-wrap gap-2">
        {choice && (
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

// ---------------------------------------------------------------- correction details (decided with Hamayel: option 1c)
type Details = { op: string; value: string; drugs: string; months: string; min_count: string; intolerance_counts: boolean; established: boolean };

function detailsFrom(p: Record<string, unknown> | null): Details {
  const q = (p ?? {}) as Record<string, unknown>;
  const days = typeof q.min_days === "number" ? q.min_days : null;
  return {
    op: typeof q.op === "string" ? q.op : "gte",
    value: q.value != null ? String(q.value) : "",
    drugs: Array.isArray(q.drug_classes) && q.drug_classes.length ? (q.drug_classes as string[]).join(", ")
      : Array.isArray(q.drugs) ? (q.drugs as string[]).join(", ") : "",
    months: days ? String(Math.round(days / 30)) : "",
    min_count: q.min_count != null ? String(q.min_count) : "1",
    intolerance_counts: Boolean(q.intolerance_counts),
    established: Boolean(q.before_request_only),
  };
}

/** Only the fields the chosen type uses; the backend checks them and turns them into the matcher's details. */
function detailsFor(check: string, d: Details): Record<string, unknown> | null {
  if (check === "age") return { op: d.op, value: d.value };
  if (check === "no_concurrent_drug") return { drugs: d.drugs };
  if (check === "prior_therapy") return { drugs: d.drugs, months: d.months, min_count: d.min_count, intolerance_counts: d.intolerance_counts };
  if (check === "current_therapy") return { drugs: d.drugs, months: d.months, established: d.established };
  return null;
}

const field = "mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm font-normal outline-none focus:ring-2 focus:ring-brand";

function DetailFields({ check, d, set }: { check: string; d: Details; set: (d: Details) => void }) {
  const up = (k: keyof Details, v: string | boolean) => set({ ...d, [k]: v });
  if (check === "attestation" || check === "other") {
    return <p className="mt-3 rounded-2xl bg-canvas px-4 py-3 text-xs text-ink-soft">
      {check === "attestation" ? "No details needed: staff will need a clinician's signed statement for this line."
        : "No details needed: staff will need to attach a document for this line."}</p>;
  }
  if (check === "age") {
    return (
      <div className="mt-3 grid grid-cols-2 gap-2">
        <label className="text-sm font-semibold">Rule
          <select value={d.op} onChange={(e) => up("op", e.target.value)} className={field}>
            <option value="gte">at least</option><option value="gt">older than</option>
            <option value="lte">at most</option><option value="lt">younger than</option>
          </select>
        </label>
        <label className="text-sm font-semibold">Age (years)
          <input value={d.value} onChange={(e) => up("value", e.target.value)} inputMode="numeric" placeholder="e.g. 18" className={field} />
        </label>
      </div>
    );
  }
  return (
    <div className="mt-3 grid gap-2">
      <label className="text-sm font-semibold">Drugs
        <input value={d.drugs} onChange={(e) => up("drugs", e.target.value)} placeholder="e.g. methotrexate, Humira, TNF_inhibitors" className={field} />
        <span className="mt-1 block text-xs font-normal text-ink-soft">Comma-separated. Ingredient or brand names, or a drug class (csDMARD, TNF_inhibitors, JAK_inhibitors, ICS, systemic_corticosteroids, H1_antihistamines…).</span>
      </label>
      {check !== "no_concurrent_drug" && (
        <label className="text-sm font-semibold">For at least (months) <span className="font-normal text-ink-soft">(leave empty if the policy gives no length)</span>
          <input value={d.months} onChange={(e) => up("months", e.target.value)} inputMode="numeric" placeholder="e.g. 3" className={field} />
        </label>
      )}
      {check === "prior_therapy" && (
        <>
          <label className="text-sm font-semibold">How many of these drugs
            <input value={d.min_count} onChange={(e) => up("min_count", e.target.value)} inputMode="numeric" className={field} />
          </label>
          <label className="flex items-center gap-2 text-sm font-semibold">
            <input type="checkbox" checked={d.intolerance_counts} onChange={(e) => up("intolerance_counts", e.target.checked)} className="accent-brand" />
            An intolerance (allergy) to the drug also counts
          </label>
        </>
      )}
      {check === "current_therapy" && (
        <label className="flex items-center gap-2 text-sm font-semibold">
          <input type="checkbox" checked={d.established} onChange={(e) => up("established", e.target.checked)} className="accent-brand" />
          &ldquo;Established on&rdquo; the drug: count earlier orders and doses, not just an active order today
        </label>
      )}
    </div>
  );
}