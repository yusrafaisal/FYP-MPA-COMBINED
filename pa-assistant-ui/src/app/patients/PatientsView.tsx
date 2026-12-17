"use client";

import { useMemo, useState } from "react";
import { CalendarDays, Search } from "lucide-react";
import { api } from "@/lib/api";
import { DISEASE, fmtDate } from "@/lib/labels";
import { useLoad } from "@/lib/useLoad";
import { GenerateRequest } from "@/components/GenerateRequest";
import { Avatar, LoadError, PayerChip } from "@/components/ui";

const FILTERS = [
  { id: "all", label: "Everyone" },
  { id: "ra", label: "Rheumatoid arthritis" },
  { id: "asthma", label: "Asthma" },
  { id: "ad", label: "Atopic dermatitis" },
] as const;

const PAGE_SIZE = 25;

// Admin only: pick a patient and generate a PA request for a drug and an insurer.
export default function PatientsView() {
  const [version, setVersion] = useState(0);
  const { data, error, loading } = useLoad(api.listRequestPatients, [version]);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["id"]>("all");
  const [page, setPage] = useState(0);

  const rows = useMemo(() => (data ?? [])
    .filter((p) =>
      (filter === "all" || p.disease === filter) &&
      `${p.display_name} ${p.patient_id} ${p.requested_drug} ${p.payer}`.toLowerCase().includes(q.toLowerCase()))
    // Newest request first.
    .sort((a, b) => b.request_date.localeCompare(a.request_date)),
  [data, q, filter]);

  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const at = Math.min(page, pages - 1);
  const shown = rows.slice(at * PAGE_SIZE, (at + 1) * PAGE_SIZE);

  return (
    <>
      <div className="rise mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-4xl font-extrabold tracking-tight">Patients</h1>
          <p className="mt-1.5 text-ink-soft">Pick a patient and generate a PA request for clinic staff.</p>
        </div>
        <div className="flex w-full flex-wrap items-center gap-3 sm:w-auto">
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
      </div>

      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} back={{ href: "/users", label: "Back to users" }} />}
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
                </div>
              </div>
              <div className="min-w-0">
                <span className={`inline-block rounded-full px-2.5 py-1 text-[11px] font-bold ${d.tint} ${d.deep}`}>{d.name} · {p.icd10}</span>
                <p className="mt-1.5 flex items-center gap-1.5 text-xs text-ink-soft"><CalendarDays size={13} /> Requested {fmtDate(p.request_date)}</p>
              </div>
              <div className="min-w-0">
                <p className="text-[10px] font-bold uppercase tracking-wider text-ink-soft">From the chart</p>
                <p className="text-sm font-extrabold">{p.requested_drug}</p>
                <div className="mt-1"><PayerChip payer={p.payer} plan={p.plan_type} /></div>
              </div>
              <div className="flex flex-wrap items-center justify-end gap-2">
                {p.requests.map((r) => (
                  <span key={r.request_id} title={r.state === "no_record" ? "No approved rule record yet; the KB reviewer has been asked for one" : "Waiting for clinic staff"}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${r.state === "no_record" ? "bg-butter text-butter-deep" : "bg-lavender text-lavender-deep"}`}>
                    Requested: {r.drug} · {r.payer}
                  </span>
                ))}
                <GenerateRequest patient={p} onDone={() => setVersion((v) => v + 1)} />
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
