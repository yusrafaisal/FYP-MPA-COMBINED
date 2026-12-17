"use client";

import Link from "next/link";
import { useState } from "react";
import { Activity, Clock, FileText, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, patientStatus } from "@/lib/labels";
import type { PatientSummary } from "@/lib/types";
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

function StaffHome({ name }: { name: string }) {
  const [version, setVersion] = useState(0);
  const { data: patients, error } = useLoad(api.listPatients, [version]);
  const ps = patients ?? [];
  const count = (s: ReturnType<typeof patientStatus>) => ps.filter((p) => patientStatus(p) === s).length;
  // While loading, show "…" instead of a misleading 0.
  const n = (s: ReturnType<typeof patientStatus>) => (patients ? count(s) : "…");
  const waiting = count("waiting");
  // Newest request first.
  const latest = [...ps].sort((a, b) => b.request_date.localeCompare(a.request_date)).slice(0, 5);

  return (
    <>
      <Greeting name={name} line={
        patients ? <>You have <b className="text-ink">{waiting} request{waiting === 1 ? "" : "s"}</b> waiting for a chart check</> : "Loading your queue…"}>
        <Link href="/patients" className="rounded-full bg-white px-5 py-3 text-sm font-bold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
          All patients
        </Link>
      </Greeting>

      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} />}

      <div className="grid gap-5">
        <div className="grid grid-cols-2 gap-5 xl:grid-cols-4">
          <StatTile label="Waiting for a check" value={n("waiting")} unit="patients" icon={Clock}
            tint="bg-lavender" deep="text-lavender-deep" href="/patients?status=waiting" />
          <StatTile label="Ready to submit" value={n("ready")} unit="patients" icon={ShieldCheck}
            tint="bg-mint" deep="text-mint-deep" delay={60} href="/patients?status=ready" />
          <StatTile label="Need documents or review" value={n("docs")} unit="patients" icon={FileText}
            tint="bg-butter" deep="text-butter-deep" delay={120} href="/patients?status=docs" />
          <StatTile label="Don't meet policy" value={n("notmet")} unit="patients" icon={Activity}
            tint="bg-peach" deep="text-peach-deep" delay={180} href="/patients?status=notmet" />
        </div>

        <div className="grid gap-5 xl:grid-cols-[1.4fr_1fr]">
          <section className="card rise bg-gradient-to-b from-white to-[#f7f5ff] p-6" style={{ animationDelay: "200ms" }}>
            <h2 className="text-lg font-bold">Latest requests</h2>
            <p className="mb-4 text-xs text-ink-soft">Newest drug requests first</p>
            <ul className="space-y-2.5">
              {latest.map((p) => <RequestRow key={p.patient_id} p={p} />)}
            </ul>
          </section>

          <section className="card rise p-6" style={{ animationDelay: "260ms" }}>
            <h2 className="text-lg font-bold">Policies in play</h2>
            <p className="mb-3 text-xs text-ink-soft">Payer rule records your patients are checked against</p>
            <ul className="divide-y divide-line text-sm">
              {policyList(ps).map((t) => (
                <li key={t.key} className="flex items-baseline justify-between gap-3 py-2">
                  <span className="font-bold">{t.drug}</span>
                  <span className="truncate text-xs text-ink-soft">{t.payer} · {t.plan}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
    </>
  );
}

function RequestRow({ p }: { p: PatientSummary }) {
  const e = p.last_evaluation;
  return (
    <li className="flex items-center gap-3 rounded-2xl bg-white p-2.5 shadow-[0_1px_2px_rgb(29_26_58/0.05)]">
      <Avatar name={p.display_name} size={40} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-bold">{p.display_name}</p>
        <p className="truncate text-[11px] text-ink-soft">{p.requested_drug} · {p.payer} · {fmtDate(p.request_date)}</p>
      </div>
      {e ? (
        <Link href={`/evaluations/${e.evaluation_id}`}><StatusPill e={e} /></Link>
      ) : <EvaluateButton patient={p} variant="small" />}
    </li>
  );
}

/** One row per rule record that at least one patient is checked against. */
function policyList(ps: PatientSummary[]) {
  const map = new Map<string, { key: string; drug: string; payer: string; plan: string }>();
  for (const p of ps) {
    if (!p.record_id || map.has(p.record_id)) continue;
    map.set(p.record_id, { key: p.record_id, drug: p.requested_drug, payer: p.payer, plan: p.plan_type });
  }
  return [...map.values()].sort((a, b) => a.drug.localeCompare(b.drug) || a.payer.localeCompare(b.payer));
}
