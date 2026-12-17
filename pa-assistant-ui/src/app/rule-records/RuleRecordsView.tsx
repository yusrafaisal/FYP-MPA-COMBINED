"use client";

import Link from "next/link";
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { RuleRecordSummary } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { LoadError } from "@/components/ui";
import { RecordTile, StatusChip } from "@/components/RecordTile";

// All rule records by disease. Versions of the same drug + payer + plan are grouped: the newest (and the one in
// use) show as tiles, the rest fold away. KB reviewers see how many flagged items are still open.
export default function RuleRecordsView() {
  const { user } = useAuth();
  const isKb = user?.role === "kb_reviewer";
  const [version, setVersion] = useState(0);
  const { data, error } = useLoad(api.listRuleRecords, [version]);
  const items = useLoad(async () => (isKb ? api.listReviewItems({ status: "open" }) : []), [isKb]);
  const openCount = (id: string) => (isKb ? (items.data ?? []).filter((i) => i.record_id === id && i.group !== "note").length : undefined);
  const groups = [
    { id: "ra", title: "Rheumatoid arthritis" },
    { id: "asthma", title: "Asthma" },
  ];
  return (
    <>
      <div className="rise mb-6">
        <h1 className="text-4xl font-extrabold tracking-tight">Rule records</h1>
      </div>
      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} />}
      {groups.map((g) => {
        const rs = (data ?? []).filter((r) => r.diseases.includes(g.id));
        if (!rs.length) return null;
        const byBase = new Map<string, RuleRecordSummary[]>();
        for (const r of rs) byBase.set(r.base_id ?? r.record_id, [...(byBase.get(r.base_id ?? r.record_id) ?? []), r]);
        return (
          <section key={g.id} className="card rise mb-5 p-6">
            <h2 className="mb-4 text-lg font-bold">{g.title} <span className="text-sm font-semibold text-ink-soft">· {byBase.size} records</span></h2>
            <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {[...byBase.entries()].map(([base, versions]) => <VersionGroup key={base} versions={versions} openCount={openCount} />)}
            </div>
          </section>
        );
      })}
    </>
  );
}

function VersionGroup({ versions, openCount }: { versions: RuleRecordSummary[]; openCount: (id: string) => number | undefined }) {
  const [more, setMore] = useState(false);
  const sorted = [...versions].sort((a, b) => (b.version ?? 0) - (a.version ?? 0));
  const newest = sorted[0];
  const inUse = sorted.find((r) => r.in_use);
  // Always show the newest version and, if different, the one patient checks use.
  const shown = inUse && inUse !== newest ? [newest, inUse] : [newest];
  const older = sorted.filter((r) => !shown.includes(r));
  return (
    <div className="grid gap-2">
      {shown.map((r) => <RecordTile key={r.record_id} r={r} open={openCount(r.record_id)} />)}
      {older.length > 0 && (
        <div>
          <button onClick={() => setMore(!more)} className="flex w-full items-center justify-between rounded-2xl bg-canvas px-3 py-2 text-left text-xs font-semibold text-ink-soft">
            <span>{older.length} older version{older.length === 1 ? "" : "s"}</span>
            <ChevronDown size={14} className={`transition ${more ? "rotate-180" : ""}`} />
          </button>
          {more && (
            <ul className="mt-2 grid gap-1.5">
              {older.map((r) => (
                <li key={r.record_id}>
                  <Link href={`/rule-records/${r.record_id}`} className="flex items-center justify-between gap-2 rounded-2xl bg-white px-3 py-2 text-xs font-semibold ring-1 ring-line hover:ring-brand/40">
                    <span>{r.version != null ? `v${r.version}` : r.record_id} · {r.criteria_count} criteria</span>
                    <span className="text-[11px] font-bold"><StatusChip r={r} /></span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
