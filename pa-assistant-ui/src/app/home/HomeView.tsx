"use client";

import Link from "next/link";
import { useState } from "react";
import { Activity, Clock, FileText, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { STATUS_LABEL, fmtDate, requestStatus, type PatientStatus } from "@/lib/labels";
import type { PaRequest } from "@/lib/types";
import { useGreeting, useLoad } from "@/lib/useLoad";
import { EvaluateButton } from "@/components/EvaluateButton";
import { Avatar, LoadError, StatTile, StatusPill } from "@/components/ui";

// Clinic staff landing page. KB reviewers land on /review and admins on /users (SDS section 8).
export default function HomeView() {
  const { user } = useAuth();
  if (!user) return null;
  return <StaffHome name={user.display_name} />;
}

export function Greeting({ name, line, children }: { name: string; line: React.ReactNode; children?: React.ReactNode }) {
  const g = useGreeting();
  return (
    <div className="rise mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-4xl font-extrabold tracking-tight">{g}, {name.split(" ")[0]}</h1>
        {line ? <p className="mt-1.5 text-lg text-ink-soft">{line}</p> : null}
      </div>
      <div className="flex items-center gap-3">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ clinic staff */

const PAGE_SIZE = 25;

// Clinic staff work only from PA requests made by the admin. Tiles count requests and filter the list below them.
function StaffHome({ name }: { name: string }) {
  const [version, setVersion] = useState(0);
  const { data: requests, error } = useLoad(api.listPaRequests, [version]);
  const [filter, setFilter] = useState<PatientStatus | "all">("all");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const rs = requests ?? [];
  const count = (s: PatientStatus) => rs.filter((r) => requestStatus(r) === s).length;
  // While loading, show "…" instead of a misleading 0.
  const n = (s: PatientStatus) => (requests ? count(s) : "…");
  const waiting = count("waiting");
  // Newest request first (the backend already sorts, but sample mode and later changes should not depend on it).
  const shown = [...rs].filter((r) => filter === "all" || requestStatus(r) === filter)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));

  function pick(s: PatientStatus) {
    setFilter((f) => (f === s ? "all" : s));
    setLimit(PAGE_SIZE);
  }

  return (
    <>
      <Greeting name={name} line={
        requests ? <>You have <b className="text-ink">{waiting} request{waiting === 1 ? "" : "s"}</b> waiting for a chart check</> : "Loading your requests…"} />

      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} />}

      <div className="grid gap-5">
        <div className="grid grid-cols-2 gap-5 xl:grid-cols-4">
          <FilterTile active={filter === "waiting"} onClick={() => pick("waiting")}>
            <StatTile label="Waiting for a check" value={n("waiting")} unit="requests" icon={Clock} tint="bg-lavender" deep="text-lavender-deep" />
          </FilterTile>
          <FilterTile active={filter === "ready"} onClick={() => pick("ready")}>
            <StatTile label="Ready to submit" value={n("ready")} unit="requests" icon={ShieldCheck} tint="bg-mint" deep="text-mint-deep" delay={60} />
          </FilterTile>
          <FilterTile active={filter === "docs"} onClick={() => pick("docs")}>
            <StatTile label="Need documents or review" value={n("docs")} unit="requests" icon={FileText} tint="bg-butter" deep="text-butter-deep" delay={120} />
          </FilterTile>
          <FilterTile active={filter === "notmet"} onClick={() => pick("notmet")}>
            <StatTile label="Don't meet policy" value={n("notmet")} unit="requests" icon={Activity} tint="bg-peach" deep="text-peach-deep" delay={180} />
          </FilterTile>
        </div>

        <section className="card rise bg-gradient-to-b from-white to-[#f7f5ff] p-6" style={{ animationDelay: "200ms" }}>
          <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 className="text-lg font-bold">Requests</h2>
              <p className="text-xs text-ink-soft">
                {filter === "all" ? "Newest first, including the ones already checked" : `Showing: ${STATUS_LABEL[filter]}`}
              </p>
            </div>
            {filter !== "all" && (
              <button onClick={() => setFilter("all")} className="rounded-full bg-white px-4 py-2 text-xs font-bold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
                Show all
              </button>
            )}
          </div>
          <ul className="space-y-2.5">
            {shown.slice(0, limit).map((r) => <RequestRow key={r.request_id} r={r} />)}
            {requests && shown.length === 0 && (
              <li className="rounded-2xl bg-white p-6 text-center text-sm text-ink-soft">
                {rs.length === 0 ? "No requests yet. They appear here once the admin generates them." : "No requests with this status."}
              </li>
            )}
          </ul>
          {shown.length > limit && (
            <button onClick={() => setLimit((l) => l + PAGE_SIZE)} className="mt-4 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
              Show more ({shown.length - limit} left)
            </button>
          )}
        </section>
      </div>
    </>
  );
}

function FilterTile({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button onClick={onClick} aria-pressed={active}
      className={`rounded-[1.75rem] text-left transition ${active ? "ring-2 ring-ink" : "opacity-95 hover:opacity-100"}`}>
      {children}
    </button>
  );
}

function RequestRow({ r }: { r: PaRequest }) {
  const e = r.last_evaluation;
  return (
    <li className="flex flex-wrap items-center gap-3 rounded-2xl bg-white p-2.5 shadow-[0_1px_2px_rgb(29_26_58/0.05)]">
      <Avatar name={r.patient.display_name} size={40} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-bold">{r.patient.display_name}</p>
        <p className="truncate text-[11px] text-ink-soft">{r.drug} · {r.payer} · requested {fmtDate(r.created_at)}</p>
        {!r.record_id && <p className="mt-0.5 text-[11px] font-semibold text-butter-deep">No rule record exists for this drug and payer yet, so the chart can&apos;t be checked.</p>}
      </div>
      {e ? (
        <div className="flex items-center gap-2">
          <Link href={`/evaluations/${e.evaluation_id}`} title="Open the result"><StatusPill e={e} /></Link>
        </div>
      ) : <EvaluateButton request={r} variant="small" />}
    </li>
  );
}
