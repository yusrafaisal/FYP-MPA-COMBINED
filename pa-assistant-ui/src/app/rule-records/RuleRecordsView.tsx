"use client";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLoad } from "@/lib/useLoad";
import { RecordTile } from "@/components/RecordTile";

// All rule records by disease. KB reviewers see how many flagged items are still open.
export default function RuleRecordsView() {
  const { user } = useAuth();
  const isKb = user?.role === "kb_reviewer";
  const { data, error } = useLoad(api.listRuleRecords);
  const items = useLoad(async () => (isKb ? api.listReviewItems({ status: "open" }) : []), [isKb]);
  const openCount = (id: string) => (isKb ? (items.data ?? []).filter((i) => i.record_id === id).length : undefined);
  const groups = [
    { id: "ra", title: "Rheumatoid arthritis" },
    { id: "asthma", title: "Asthma" },
  ];
  return (
    <>
      <div className="rise mb-6">
        <h1 className="text-4xl font-extrabold tracking-tight">Rule records</h1>
        <p className="mt-1.5 text-lg text-ink-soft">Each payer policy turned into a checklist the matcher can run. Open one to see its criteria and policy sections.</p>
      </div>
      {error && <p className="card p-6 text-peach-deep">{error}</p>}
      {groups.map((g) => {
        const rs = (data ?? []).filter((r) => r.diseases.includes(g.id));
        if (!rs.length) return null;
        return (
          <section key={g.id} className="card rise mb-5 p-6">
            <h2 className="mb-4 text-lg font-bold">{g.title} <span className="text-sm font-semibold text-ink-soft">· {rs.length} records</span></h2>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {rs.map((r) => <RecordTile key={r.record_id} r={r} open={openCount(r.record_id)} />)}
            </div>
          </section>
        );
      })}
    </>
  );
}
