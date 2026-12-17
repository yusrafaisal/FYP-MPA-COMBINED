"use client";

import Link from "next/link";
import { Activity, CalendarDays, Clock, FileText, HeartPulse, ShieldCheck, Sparkles, Wind } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { DISEASE, fmtDate } from "@/lib/labels";
import type { PatientSummary } from "@/lib/types";
import { useGreeting, useLoad } from "@/lib/useLoad";
import { EvaluateButton } from "@/components/EvaluateButton";
import { Avatar, CornerLink, MiniBars, PayerChip, StatusPill, Sparkline, StatTile } from "@/components/ui";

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
        <p className="mt-1.5 text-lg text-ink-soft">{line}</p>
      </div>
      <div className="flex items-center gap-3">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ clinic staff */

function StaffHome({ name }: { name: string }) {
  const { data: patients } = useLoad(api.listPatients);
  const ps = patients ?? [];
  const waiting = ps.filter((p) => !p.last_evaluation);
  const ready = ps.filter((p) => p.last_evaluation?.decision === "pass");
  const notMet = ps.filter((p) => p.last_evaluation?.root_result_if_attested === "Not Met");
  const needsDocs = ps.filter((p) => p.last_evaluation && p.last_evaluation.decision !== "pass"
    && p.last_evaluation.root_result_if_attested !== "Not Met");
  const next = waiting[0] ?? ps[0];

  return (
    <>
      <Greeting name={name} line={
        patients ? <>You have <b className="text-ink">{waiting.length} request{waiting.length === 1 ? "" : "s"}</b> waiting for a chart check</> : "Loading your queue…"}>
        <Link href="/patients" className="rounded-full bg-white px-5 py-3 text-sm font-bold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
          All patients
        </Link>
      </Greeting>

      <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
        <div className="grid min-w-0 gap-5">
          <div className="grid grid-cols-2 gap-5 xl:grid-cols-4">
            <StatTile label="Waiting for a check" value={waiting.length} unit="patients" icon={Clock}
              tint="bg-lavender" deep="text-lavender-deep">
              <Sparkline points={[3, 5, 4, 7, 5, 8, 6, waiting.length + 4]} color="#5b4bdb" />
            </StatTile>
            <StatTile label="Ready to submit" value={ready.length} unit="once signed" icon={ShieldCheck}
              tint="bg-mint" deep="text-mint-deep" delay={60}>
              <MiniBars values={[2, 3, 2, 4, 3, 5, 4, ready.length + 3]} color="#1f9d6b" />
            </StatTile>
            <StatTile label="Need documents or review" value={needsDocs.length} unit="patients" icon={FileText}
              tint="bg-butter" deep="text-butter-deep" delay={120}>
              <div className="h-10">
                <div className="mt-3 h-3 w-full overflow-hidden rounded-full bg-butter">
                  <div className="h-full rounded-full bg-butter-deep" style={{ width: `${ps.length ? (needsDocs.length / ps.length) * 100 : 0}%` }} />
                </div>
                <p className="mt-1.5 text-[11px] text-ink-soft">of {ps.length} patients checked or waiting</p>
              </div>
            </StatTile>
            <StatTile label="Don't meet policy" value={notMet.length} unit="patients" icon={Activity}
              tint="bg-peach" deep="text-peach-deep" delay={180}>
              <Sparkline points={[1, 2, 1, 3, 2, 2, 1, notMet.length + 1]} color="#e2552f" />
            </StatTile>
          </div>

          <div className="grid gap-5 xl:grid-cols-[1fr_1.25fr]">
            <section className="card rise bg-gradient-to-b from-white to-[#f7f5ff] p-6" style={{ animationDelay: "200ms" }}>
              <div className="mb-4 flex items-start justify-between">
                <div>
                  <h2 className="text-lg font-bold">Latest requests</h2>
                  <p className="text-xs text-ink-soft">Newest drug requests on your list</p>
                </div>
                <CornerLink href="/patients" label="All patients" />
              </div>
              <ul className="space-y-2.5">
                {ps.slice(0, 5).map((p) => <RequestRow key={p.patient_id} p={p} />)}
              </ul>
            </section>

            <section className="card rise p-6" style={{ animationDelay: "260ms" }}>
              <div className="mb-4 flex items-start justify-between">
                <div>
                  <h2 className="text-lg font-bold">Policies in play</h2>
                  <p className="text-xs text-ink-soft">Payer rule records your patients are checked against</p>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                {policyTiles(ps).map((t, i) => (
                  <div key={t.key} className={`relative overflow-hidden rounded-3xl p-4 ${t.tint}`}>
                    <span className="absolute right-4 top-3 text-xs font-bold text-ink/30">0{i + 1}</span>
                    <span className="grid h-11 w-11 place-items-center rounded-2xl bg-white/70">
                      <t.icon size={22} className={t.deep} />
                    </span>
                    <p className="mt-6 text-base font-extrabold">{t.drug}</p>
                    <p className="text-xs text-ink-soft">{t.payer} · {t.disease}</p>
                    <p className="mt-3 text-xs font-semibold"><b className="text-lg">{t.count}</b> patients</p>
                  </div>
                ))}
                <div className="dotted grid place-items-center rounded-3xl border-2 border-dashed border-line p-4 text-center">
                  <div>
                    <span className="mx-auto grid h-11 w-11 place-items-center rounded-full bg-ink text-white"><Sparkles size={18} /></span>
                    <p className="mt-3 text-xs font-semibold text-ink-soft">Dupixent · UHC<br />(atopic dermatitis) coming</p>
                  </div>
                </div>
              </div>
            </section>
          </div>
        </div>

        {next && <UpNext p={next} />}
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

function policyTiles(ps: PatientSummary[]) {
  const map = new Map<string, { key: string; drug: string; payer: string; disease: string; count: number; tint: string; deep: string; icon: typeof HeartPulse }>();
  for (const p of ps) {
    if (!p.record_id) continue;
    const t = map.get(p.record_id) ?? {
      key: p.record_id, drug: p.requested_drug, payer: p.payer, disease: DISEASE[p.disease].name, count: 0,
      tint: DISEASE[p.disease].tint, deep: DISEASE[p.disease].deep, icon: p.disease === "asthma" ? Wind : HeartPulse,
    };
    t.count++;
    map.set(p.record_id, t);
  }
  return [...map.values()];
}

function UpNext({ p }: { p: PatientSummary }) {
  const d = DISEASE[p.disease];
  return (
    <aside className="rise relative flex flex-col overflow-hidden rounded-[var(--radius-card)] bg-gradient-to-b from-[#e8e2ff] via-[#f3e9ff] to-[#ffe6da] p-6 shadow-[var(--shadow-soft)]" style={{ animationDelay: "120ms" }}>
      <div className="flex items-start justify-between">
        <h2 className="text-lg font-bold">{p.last_evaluation ? "Recently checked" : "Up next"}</h2>
        <CornerLink href="/patients" label="Patients" />
      </div>
      <p className="mt-6 text-3xl font-extrabold leading-tight tracking-tight">{p.display_name}</p>
      <span className={`mt-2 inline-flex w-fit items-center gap-1.5 rounded-full px-3 py-1 text-xs font-bold ${d.tint} ${d.deep}`}>
        {d.name}
      </span>
      <div className="relative my-4 grid h-48 place-items-center">
        <span className="absolute h-44 w-44 rounded-full bg-white/40" />
        <span className="absolute h-32 w-32 rounded-full bg-white/60" />
        <span className="relative"><Avatar name={p.display_name} size={96} /></span>
      </div>
      <div className="rounded-3xl bg-white/80 p-4 backdrop-blur">
        <p className="text-sm font-bold">About this request</p>
        <p className="mt-1 text-xs leading-relaxed text-ink-soft">
          {p.age}-year-old {p.sex} with {d.name.toLowerCase()} ({p.icd10}). {p.requested_drug} requested under {p.payer} {p.plan_type}.
        </p>
        <div className="mt-3 flex flex-wrap gap-2 text-xs font-semibold">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-canvas px-2.5 py-1"><CalendarDays size={13} /> {fmtDate(p.request_date)}</span>
          <PayerChip payer={p.payer} />
        </div>
      </div>
      <div className="mt-5 flex justify-center">
        {p.last_evaluation
          ? <Link href={`/evaluations/${p.last_evaluation.evaluation_id}`} className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white">Open result</Link>
          : <EvaluateButton patient={p} label="Evaluate now" />}
      </div>
    </aside>
  );
}

