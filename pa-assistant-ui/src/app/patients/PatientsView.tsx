"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { CalendarDays, Search, Sparkles } from "lucide-react";
import { USING_MOCK, api } from "@/lib/api";
import { DISEASE, STATUS_LABEL, fmtDate, patientStatus, type PatientStatus } from "@/lib/labels";
import { useLoad } from "@/lib/useLoad";
import { EvaluateButton } from "@/components/EvaluateButton";
import { ImportPatient } from "@/components/ImportPatient";
import { Avatar, LoadError, PayerChip, StatusPill } from "@/components/ui";

const FILTERS = [
  { id: "all", label: "Everyone" },
  { id: "ra", label: "Rheumatoid arthritis" },
  { id: "asthma", label: "Asthma" },
  { id: "ad", label: "Atopic dermatitis" },
] as const;

const STATUSES = Object.keys(STATUS_LABEL) as PatientStatus[];
const PAGE_SIZE = 25;

export default function PatientsView() {
  const router = useRouter();
  const params = useSearchParams();
  // The dashboard tiles open this page as /patients?status=ready and so on.
  const statusParam = params.get("status");
  const status = STATUSES.includes(statusParam as PatientStatus) ? (statusParam as PatientStatus) : "all";

  const [version, setVersion] = useState(0);
  const { data, error, loading } = useLoad(api.listPatients, [version]);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["id"]>("all");
  const [page, setPage] = useState(0);

  const rows = useMemo(() => (data ?? [])
    .filter((p) =>
      (filter === "all" || p.disease === filter) &&
      (status === "all" || patientStatus(p) === status) &&
      `${p.display_name} ${p.patient_id} ${p.requested_drug} ${p.payer}`.toLowerCase().includes(q.toLowerCase()))
    // Newest request first.
    .sort((a, b) => b.request_date.localeCompare(a.request_date)),
  [data, q, filter, status]);

  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const at = Math.min(page, pages - 1);
  const shown = rows.slice(at * PAGE_SIZE, (at + 1) * PAGE_SIZE);

  function setStatus(s: string) {
    setPage(0);
    router.replace(s === "all" ? "/patients" : `/patients?status=${s}`, { scroll: false });
  }

  return (
    <>
      <div className="rise mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-4xl font-extrabold tracking-tight">Patients</h1>
        </div>
        <div className="flex w-full flex-wrap items-center gap-3 sm:w-auto">
        <ImportPatient onImported={() => setVersion((v) => v + 1)} />
        <label className="flex w-full items-center gap-2.5 rounded-full bg-white px-4 py-3 shadow-[var(--shadow-soft)] focus-within:ring-2 focus-within:ring-brand sm:w-80">
          <Search size={18} className="text-ink-soft" />
          <input value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} placeholder="Search name, drug or payer"
            className="w-full bg-transparent text-sm outline-none" />
        </label>
        </div>
      </div>

      <div className="rise mb-5 flex flex-wrap items-center gap-2" style={{ animationDelay: "60ms" }}>
        {FILTERS.map((f) => {
          const n = f.id === "all" ? data?.length ?? 0 : (data ?? []).filter((p) => p.disease === f.id).length;
          const on = filter === f.id;
          return (
            <button key={f.id} onClick={() => { setFilter(f.id); setPage(0); }}
              className={`flex items-center gap-2 rounded-full px-4 py-2 text-sm font-semibold transition ${
                on ? "bg-ink text-white shadow-md" : "bg-white text-ink-soft shadow-[var(--shadow-soft)] hover:text-ink"}`}>
              {f.label}
              <span className={`rounded-full px-2 text-xs ${on ? "bg-white/20" : "bg-canvas"}`}>{n}</span>
            </button>
          );
        })}
        <label className="ml-auto flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)]">
          <span className="text-ink-soft">Status</span>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className="bg-transparent font-semibold outline-none">
            <option value="all">All</option>
            {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
        </label>
      </div>

      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} back={{ href: "/home", label: "Back to dashboard" }} />}
      {loading && <p className="card p-6 text-ink-soft">Loading patients…</p>}

      <ul className="grid gap-3">
        {shown.map((p, i) => {
          const d = DISEASE[p.disease];
          return (
            <li key={p.patient_id} className="card rise grid items-center gap-4 p-4 sm:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_auto]"
              style={{ animationDelay: `${100 + i * 20}ms` }}>
              <div className="flex min-w-0 items-center gap-3">
                <Avatar name={p.display_name} size={48} />
                <div className="min-w-0">
                  <p className="truncate font-bold">{p.display_name}</p>
                  <p className="truncate text-xs text-ink-soft">{p.age} y · {p.sex}</p>
                  {USING_MOCK && p.scenario && (
                    <p className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-brand"><Sparkles size={11} /> {p.scenario}</p>
                  )}
                </div>
              </div>
              <div className="min-w-0">
                <span className={`inline-block rounded-full px-2.5 py-1 text-[11px] font-bold ${d.tint} ${d.deep}`}>{d.name} · {p.icd10}</span>
                <p className="mt-1.5 flex items-center gap-1.5 text-xs text-ink-soft"><CalendarDays size={13} /> Requested {fmtDate(p.request_date)}</p>
              </div>
              <div className="min-w-0">
                <p className="text-sm font-extrabold">{p.requested_drug}</p>
                <div className="mt-1"><PayerChip payer={p.payer} plan={p.plan_type} /></div>
              </div>
              <div className="flex items-center justify-end gap-3">
                {p.last_evaluation ? (
                  <>
                    <Link href={`/evaluations/${p.last_evaluation.evaluation_id}`} title="Open the last result"><StatusPill e={p.last_evaluation} /></Link>
                    <EvaluateButton patient={p} variant="small" />
                  </>
                ) : (
                  <>
                    {p.record_id && <span className="text-xs font-semibold text-ink-soft">Not checked yet</span>}
                    <EvaluateButton patient={p} variant="small" />
                  </>
                )}
              </div>
            </li>
          );
        })}
        {data && rows.length === 0 && (
          <li className="card dotted p-10 text-center text-ink-soft">No patients match.</li>
        )}
      </ul>

      {rows.length > PAGE_SIZE && (
        <nav className="mt-5 flex items-center justify-between gap-3" aria-label="Pages">
          <p className="text-sm text-ink-soft">Showing {at * PAGE_SIZE + 1}–{Math.min((at + 1) * PAGE_SIZE, rows.length)} of {rows.length}</p>
          <div className="flex gap-2">
            <button onClick={() => setPage(at - 1)} disabled={at === 0}
              className="rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)] enabled:hover:bg-ink enabled:hover:text-white disabled:opacity-40">Previous</button>
            <button onClick={() => setPage(at + 1)} disabled={at >= pages - 1}
              className="rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)] enabled:hover:bg-ink enabled:hover:text-white disabled:opacity-40">Next</button>
          </div>
        </nav>
      )}
    </>
  );
}
