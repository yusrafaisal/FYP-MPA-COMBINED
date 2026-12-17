"use client";

import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import {
  CalendarDays, ChevronDown, ClipboardCheck, FileText, PenLine, Printer, TriangleAlert,
} from "lucide-react";
import { api } from "@/lib/api";
import { DISEASE, LABELS, LABEL_ORDER, fmtDate, phaseLabel, verdict } from "@/lib/labels";
import type { CriterionNode, Evaluation, Evidence, GroupNode, OutstandingItem, SdsResult, TreeNode } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { EvaluateButton } from "@/components/EvaluateButton";
import { Avatar, LoadError, PayerChip, ResultBadge, Ring } from "@/components/ui";

const TONE_BG = {
  mint: "from-[#d4f6e6] via-[#ecfbf3] to-white",
  peach: "from-[#ffe0d1] via-[#fff1ea] to-white",
  butter: "from-[#fff1bf] via-[#fff8de] to-white",
  lavender: "from-[#e6e0ff] via-[#f3f0ff] to-white",
  sky: "from-[#d7ecff] via-[#ecf6ff] to-white",
};

export default function EvaluationView() {
  const { id } = useParams<{ id: string }>();
  const [version, setVersion] = useState(0);
  const ev = useLoad(() => api.getEvaluation(id), [id, version]);
  const pt = useLoad(async () => (ev.data ? api.getPatient(ev.data.patient_id) : null), [ev.data?.patient_id]);

  if (ev.error) return <LoadError message={ev.error} onRetry={() => setVersion((v) => v + 1)} back={{ href: "/patients", label: "Back to patients" }} />;
  if (!ev.data) return <p className="card p-8 text-ink-soft">Loading result…</p>;
  return <Result e={ev.data} patient={pt.data ?? null} />;
}

function Result({ e, patient }: { e: Evaluation; patient: Awaited<ReturnType<typeof api.getPatient>> | null }) {
  const v = verdict(e.root_result, e.root_result_if_attested);
  // Each "any one of these" group counts as ONE requirement, so a met group never shows its unused options as gaps.
  const { counts, metThrough } = useMemo(() => requirementCounts(e.tree), [e.tree]);
  const total = LABEL_ORDER.reduce((s, r) => s + counts[r], 0);
  const covered = useMemo(() => coveredKeys(e.tree), [e.tree]);
  const disease = patient ? DISEASE[patient.disease] : null;

  return (
    <>
      <div className="rise mb-5 flex flex-wrap items-center justify-end gap-3">
        <div className="flex gap-2">
          <button onClick={() => window.print()} className="inline-flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
            <Printer size={16} /> Print
          </button>
          {patient && <EvaluateButton patient={patient} variant="small" label="Check again" />}
        </div>
      </div>

      {/* Headline + patient */}
      <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
        <section className={`rise relative overflow-hidden rounded-[var(--radius-card)] bg-gradient-to-br ${TONE_BG[v.tone]} p-7 shadow-[var(--shadow-soft)]`}>
          <div className="flex flex-col items-start gap-6 sm:flex-row sm:items-center">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-ink-soft">
                {phaseLabel(e.therapy_phase)} · checked {fmtDate(e.created_at)}
              </p>
              <h1 className="mt-2 break-words text-4xl font-extrabold leading-tight tracking-tight sm:text-5xl">{v.title}</h1>
              <p className="mt-2 text-lg text-ink-soft">{v.sub}</p>
              <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm font-bold">
                {LABEL_ORDER.filter((r) => counts[r] > 0).map((r) => (
                  <span key={r} className={LABELS[r].fg}>{counts[r]} {r}</span>
                ))}
              </p>
              {metThrough.length > 0 && (
                <div className="mt-3 max-w-xl">
                  <p className="text-[10px] font-extrabold uppercase tracking-wider text-ink-soft">Met through</p>
                  <ul className="mt-1 space-y-0.5 text-xs text-ink-soft">
                    {metThrough.map((m, i) => (
                      <li key={i} title={m.group ?? undefined} className="line-clamp-2">{m.options.join("; ")}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="mt-5 flex flex-wrap gap-3">
                <div className="rounded-2xl bg-white/80 px-4 py-3 backdrop-blur" title="Counts the doctor's signed statements as Missing, because they are never in a chart.">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">Strict result</p>
                  <div className="mt-1.5"><ResultBadge result={e.root_result} /></div>
                </div>
                <div className="rounded-2xl bg-white/80 px-4 py-3 backdrop-blur" title="Assumes the doctor signs those statements.">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-ink-soft">Once the doctor signs</p>
                  <div className="mt-1.5"><ResultBadge result={e.root_result_if_attested} /></div>
                </div>
              </div>
            </div>
            <Ring size={168} stroke={18} segments={LABEL_ORDER.map((r) => ({ value: counts[r], color: LABELS[r].hex }))}>
              <span>
                <span className="block text-4xl font-extrabold">{counts.Met}<span className="text-xl text-ink-soft">/{total}</span></span>
                <span className="text-xs font-semibold text-ink-soft">requirements met</span>
              </span>
            </Ring>
          </div>
        </section>

        <aside className="card rise p-6" style={{ animationDelay: "80ms" }}>
          {patient ? (
            <>
              <div className="flex items-center gap-3">
                <Avatar name={patient.display_name} size={56} />
                <div className="min-w-0">
                  <p className="truncate text-lg font-extrabold">{patient.display_name}</p>
                  <p className="text-xs text-ink-soft">{patient.age} y · {patient.sex}</p>
                </div>
              </div>
              {disease && <span className={`mt-4 inline-block rounded-full px-2.5 py-1 text-[11px] font-bold ${disease.tint} ${disease.deep}`}>{disease.name} · {patient.icd10}</span>}
            </>
          ) : <p className="text-sm text-ink-soft">Loading patient…</p>}
          <dl className="mt-5 space-y-3 text-sm">
            <Row icon={ClipboardCheck} label="Drug">{patient?.requested_drug ?? "…"}</Row>
            <Row icon={FileText} label="Payer">{patient ? <span className="flex flex-wrap items-center gap-1.5"><PayerChip payer={patient.payer} /><span className="text-xs font-medium text-ink-soft">{patient.plan_type}</span></span> : "…"}</Row>
            <Row icon={CalendarDays} label="Judged as of">{fmtDate(e.as_of)}</Row>
          </dl>
        </aside>
      </div>


      {/* Tree + outstanding */}
      <div className="mt-5 grid items-start gap-5 lg:grid-cols-[1fr_380px]">
        <section className="card rise min-w-0 p-6" style={{ animationDelay: "160ms" }}>
          <h2 className="text-lg font-bold">Policy requirements</h2>
          <p className="mb-5 text-xs text-ink-soft">Each line is one requirement from the payer&apos;s policy. Tap a line to see the chart evidence.</p>
          <Group node={e.tree} depth={0} />
        </section>

        <div className="grid gap-5">
          <Outstanding items={e.outstanding} covered={covered} />
        </div>
      </div>
    </>
  );
}

function Row({ icon: Icon, label, children }: { icon: typeof FileText; label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-canvas text-ink-soft"><Icon size={15} /></span>
      <dt className="w-24 shrink-0 text-ink-soft">{label}</dt>
      <dd className="min-w-0 font-semibold">{children}</dd>
    </div>
  );
}

/* ------------------------------------------------------------------ tree */

function Group({ node, depth }: { node: GroupNode; depth: number }) {
  const l = LABELS[node.result];
  return (
    <div className={depth ? "rounded-3xl bg-canvas/70 p-3 sm:p-4" : ""}>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className={`rounded-full px-3 py-1 text-[11px] font-extrabold uppercase tracking-wider ${
          node.operator === "ALL" ? "bg-ink text-white" : "bg-brand text-white"}`}>
          {node.operator === "ALL" ? "All of these" : "Any one of these"}
        </span>
        {node.label && <span className="text-sm font-bold">{node.label.replace(/^split by hand: /, "")}</span>}
        <span className="ml-auto"><ResultBadge result={node.result} size="sm" /></span>
      </div>
      <div className="relative space-y-2.5 pl-4">
        <span className="absolute bottom-3 left-0 top-1 w-[3px] rounded-full" style={{ background: l.hex, opacity: 0.35 }} />
        {node.children.map((c: TreeNode) =>
          c.node_type === "group"
            ? <Group key={(c.label ?? "") + depth + c.children.length} node={c} depth={depth + 1} />
            : <Criterion key={c.key + c.text.slice(0, 12)} node={c} />)}
      </div>
    </div>
  );
}

function Criterion({ node }: { node: CriterionNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`overflow-hidden rounded-2xl bg-white ring-1 ring-line transition ${open ? "shadow-[var(--shadow-soft)]" : ""}`}>
      <button onClick={() => setOpen(!open)} className="flex w-full items-start gap-3 p-3.5 text-left">
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold leading-snug">{node.text}</span>
        </span>
        <span className="shrink-0"><ResultBadge result={node.result} size="sm" /></span>
        <ChevronDown size={18} className={`mt-1.5 shrink-0 text-ink-soft transition ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="border-t border-line bg-[#fbfaff] px-4 py-3.5">
          {node.reason_text && <p className="mb-3 text-xs text-ink-soft">{node.reason_text}</p>}
          {node.evidence.length ? (
            <div className="grid gap-2 sm:grid-cols-2">{node.evidence.map((x, i) => <EvidenceCard key={i} x={x} />)}</div>
          ) : (
            <p className="text-xs text-ink-soft">
              {node.reason_code === "ABSENT_CONFIRMED" ? "Proven by absence: the chart was checked and nothing forbidden was found."
                : "No chart items were used for this line."}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function EvidenceCard({ x }: { x: Evidence }) {
  return (
    <div className="rounded-2xl bg-white p-3 ring-1 ring-line">
      <div className="flex items-center justify-between gap-2">
        <span className="rounded-full bg-sky px-2 py-0.5 text-[10px] font-bold text-sky-deep">{x.resource_type}</span>
        <span className="text-[11px] text-ink-soft">{fmtDate(x.date)}</span>
      </div>
      <p className="mt-2 text-sm font-semibold leading-snug">{x.display}</p>
      {x.value !== null && <p className="mt-1 text-lg font-extrabold">{x.value} <span className="text-xs font-semibold text-ink-soft">{x.unit}</span></p>}
      <p className="mt-1 truncate font-mono text-[10px] text-ink-soft/70" title={`${x.resource_id} · ${x.path}`}>{x.resource_id} · {x.path}</p>
    </div>
  );
}

/* ------------------------------------------------------------------ outstanding */

/** Keys of criteria that sit under an "any one of these" group that is already Met:
 *  they show as outstanding in the data but don't block the request. */
function coveredKeys(root: GroupNode) {
  const out = new Set<string>();
  const walk = (n: TreeNode, covered: boolean) => {
    if (n.node_type === "criterion") { if (covered) out.add(n.key + n.text.slice(0, 20)); return; }
    const c = covered || (n.operator === "ANY" && n.result === "Met");
    n.children.forEach((ch) => walk(ch, c));
  };
  walk(root, false);
  return out;
}

/** Counts for the ring and the headline. A group of the "any one of these" kind counts as ONE requirement with the
 *  group's own result; everything else is counted line by line. Also lists the option(s) that met each met group. */
function requirementCounts(root: GroupNode) {
  const counts = Object.fromEntries(LABEL_ORDER.map((r) => [r, 0])) as Record<SdsResult, number>;
  const metThrough: { group: string | null; options: string[] }[] = [];
  const texts = (n: TreeNode): string[] => (n.node_type === "criterion" ? [n.text] : n.children.flatMap(texts));
  const optionText = (n: TreeNode) => (n.node_type === "criterion" ? n.text : (n.label ?? texts(n).join(" + ")));
  const walk = (n: TreeNode) => {
    if (n.node_type === "criterion") { counts[n.result] += 1; return; }
    if (n.operator === "ANY") {
      counts[n.result] += 1;
      if (n.result === "Met") metThrough.push({ group: n.label, options: n.children.filter((c) => c.result === "Met").map(optionText) });
      return;
    }
    n.children.forEach(walk);
  };
  walk(root);
  return { counts, metThrough };
}

function Outstanding({ items, covered }: { items: OutstandingItem[]; covered: Set<string> }) {
  const [showCovered, setShowCovered] = useState(false);
  const isCovered = (o: OutstandingItem) => covered.has(o.key + o.text.slice(0, 20));
  const sign = items.filter((o) => o.reason_code === "ATTESTATION_REQUIRED");
  const blocking = items.filter((o) => o.reason_code !== "ATTESTATION_REQUIRED" && !isCovered(o));
  const optional = items.filter((o) => o.reason_code !== "ATTESTATION_REQUIRED" && isCovered(o));

  return (
    <section className="card rise p-6" style={{ animationDelay: "200ms" }}>
      <h2 className="text-lg font-bold">To do before submitting</h2>
      <p className="mb-4 text-xs text-ink-soft">What&apos;s still open, most important first</p>

      {blocking.length === 0 && sign.length === 0 && (
        <p className="rounded-2xl bg-mint p-4 text-sm font-semibold text-mint-deep">Nothing blocking. This request is ready.</p>
      )}

      {blocking.length > 0 && (
        <Bucket title="Blocking this request" icon={TriangleAlert} tone="text-peach-deep">
          {blocking.map((o) => <Item key={o.key + o.text} o={o} />)}
        </Bucket>
      )}
      {sign.length > 0 && (
        <Bucket title="Doctor to sign" icon={PenLine} tone="text-brand">
          {sign.map((o) => <Item key={o.key + o.text} o={o} />)}
        </Bucket>
      )}
      {optional.length > 0 && (
        <div className="mt-4">
          <button onClick={() => setShowCovered(!showCovered)} className="flex w-full items-center justify-between rounded-2xl bg-canvas px-4 py-3 text-left text-xs font-semibold text-ink-soft">
            <span>{optional.length} not needed: another option already covers them</span>
            <ChevronDown size={16} className={`transition ${showCovered ? "rotate-180" : ""}`} />
          </button>
          {showCovered && <ul className="mt-2 space-y-2 opacity-70">{optional.map((o) => <Item key={o.key + o.text} o={o} />)}</ul>}
        </div>
      )}
    </section>
  );
}

function Bucket({ title, icon: Icon, tone, children }: { title: string; icon: typeof PenLine; tone: string; children: React.ReactNode }) {
  return (
    <div className="mb-4">
      <p className={`mb-2 flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wider ${tone}`}><Icon size={14} /> {title}</p>
      <ul className="space-y-2">{children}</ul>
    </div>
  );
}

function Item({ o }: { o: OutstandingItem }) {
  return (
    <li className="rounded-2xl bg-white p-3.5 ring-1 ring-line">
      <div className="mb-1.5"><ResultBadge result={o.result} size="sm" /></div>
      <p className="text-sm font-semibold leading-snug">{o.what_is_needed}</p>
      <p className="mt-1 line-clamp-2 text-[11px] text-ink-soft">{o.text}</p>
    </li>
  );
}
