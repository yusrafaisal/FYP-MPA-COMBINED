"use client";

import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/auth";
import { fmtDate } from "@/lib/labels";
import { useLoad } from "@/lib/useLoad";
import { Avatar } from "@/components/ui";

/** Admin: the audit log. */
export default function AuditView() {
  const rows = useLoad(api.listAudit);
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");

  const all = useMemo(() => rows.data ?? [], [rows.data]);
  const actors = [...new Set(all.map((r) => r.actor))].sort();
  const actions = [...new Set(all.map((r) => r.action))].sort();
  const shown = all.filter((r) => (!actor || r.actor === actor) && (!action || r.action === action));

  return (
    <>
      <div className="rise mb-6">
        <h1 className="text-4xl font-extrabold tracking-tight">Audit log</h1>
      </div>

      <div className="grid items-start gap-5">
        <section className="card rise min-w-0 p-6">
          <div className="mb-4 flex flex-wrap gap-2">
            <select value={actor} onChange={(e) => setActor(e.target.value)} className="rounded-full bg-canvas px-4 py-2 text-sm font-semibold outline-none">
              <option value="">Everyone</option>
              {actors.map((a) => <option key={a}>{a}</option>)}
            </select>
            <select value={action} onChange={(e) => setAction(e.target.value)} className="rounded-full bg-canvas px-4 py-2 text-sm font-semibold outline-none">
              <option value="">All actions</option>
              {actions.map((a) => <option key={a}>{a}</option>)}
            </select>
            <span className="ml-auto self-center text-xs text-ink-soft">{shown.length} rows</span>
          </div>
          {rows.error && <p className="text-peach-deep">{rows.error}</p>}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="text-xs uppercase tracking-wider text-ink-soft">
                <tr><th className="py-2 pr-3">#</th><th className="pr-3">When (UTC)</th><th className="pr-3">Who</th><th className="pr-3">Action</th><th className="pr-3">What</th><th>Hash</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {shown.map((r) => (
                  <tr key={r.id}>
                    <td className="py-2.5 pr-3 text-ink-soft">{r.id}</td>
                    <td className="whitespace-nowrap pr-3">{fmtDate(r.at)} {r.at.slice(11, 16)}</td>
                    <td className="pr-3">
                      <span className="flex items-center gap-2"><Avatar name={r.actor} size={26} />
                        <span><b>{r.actor}</b><span className="block text-[10px] text-ink-soft">{ROLE_LABEL[r.role]}</span></span></span>
                    </td>
                    <td className="pr-3"><span className="rounded-full bg-lavender px-2 py-0.5 text-xs font-semibold text-lavender-deep">{r.action}</span></td>
                    <td className="max-w-[220px] truncate pr-3 font-mono text-xs">{r.target}</td>
                    <td className="font-mono text-[11px] text-ink-soft" title={`hash ${r.hash}\nprevious ${r.prev_hash}`}>{r.hash.slice(0, 10)}…</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </>
  );
}
