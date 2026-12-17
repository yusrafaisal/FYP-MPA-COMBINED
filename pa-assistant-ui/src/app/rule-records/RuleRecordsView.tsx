"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { activeLatest } from "@/lib/records";
import { useLoad } from "@/lib/useLoad";
import { LoadError } from "@/components/ui";
import { RecordTile } from "@/components/RecordTile";

// Only approved (active) rule records that are in use, newest version of each. Records generated from the normalized
// folder, drafts and older versions are not shown. Clinic staff and KB reviewers see the same list.
export default function RuleRecordsView() {
  const [version, setVersion] = useState(0);
  const { data, error } = useLoad(api.listRuleRecords, [version]);
  const live = activeLatest(data ?? []);
  const groups = [
    { id: "ra", title: "Rheumatoid arthritis" },
    { id: "asthma", title: "Asthma" },
    { id: "ad", title: "Atopic dermatitis" },
  ];
  return (
    <>
      <div className="rise mb-6">
        <h1 className="text-4xl font-extrabold tracking-tight">Rule records</h1>
      </div>
      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} />}
      {data && live.length === 0 && (
        <div className="card dotted p-10 text-center text-ink-soft">No approved rule records yet.</div>
      )}
      {groups.map((g) => {
        const rs = live.filter((r) => r.diseases.includes(g.id))
          .sort((a, b) => a.drug.localeCompare(b.drug) || a.payer.localeCompare(b.payer));
        if (!rs.length) return null;
        return (
          <section key={g.id} className="card rise mb-5 p-6">
            <h2 className="mb-4 text-lg font-bold">{g.title} <span className="text-sm font-semibold text-ink-soft">· {rs.length} record{rs.length === 1 ? "" : "s"}</span></h2>
            <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {rs.map((r) => <RecordTile key={r.record_id} r={r} open={0} />)}
            </div>
          </section>
        );
      })}
    </>
  );
}
