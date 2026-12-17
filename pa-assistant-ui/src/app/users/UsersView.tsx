"use client";

import { useState } from "react";
import { UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import { ROLE_LABEL, useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/labels";
import type { Role } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import { Greeting } from "../home/HomeView";
import { Avatar } from "@/components/ui";

const ROLES: Role[] = ["clinic_staff", "kb_reviewer", "admin"];
const ROLE_TINT: Record<Role, string> = { clinic_staff: "bg-mint", kb_reviewer: "bg-lavender", admin: "bg-peach" };

/** Admin landing page (SDS section 8): create and deactivate accounts, assign roles. */
export default function UsersView() {
  const { user: me } = useAuth();
  const [version, setVersion] = useState(0);
  const users = useLoad(api.listUsers, [version]);
  const [error, setError] = useState("");

  async function change(id: string, patch: { role?: Role; is_active?: boolean }) {
    setError("");
    try { await api.updateUser(id, patch); setVersion((v) => v + 1); } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save.");
    }
  }

  return (
    <>
      <Greeting name={me?.display_name ?? ""} line={<><b className="text-ink">{users.data?.filter((u) => u.is_active).length ?? "…"} active accounts</b> across three roles</>} />
      <div className="grid items-start gap-5 lg:grid-cols-[1fr_360px]">
        <section className="card rise min-w-0 p-6">
          <h2 className="mb-4 text-lg font-bold">User accounts</h2>
          {error && <p className="mb-3 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{error}</p>}
          <ul className="grid gap-2.5">
            {(users.data ?? []).map((u) => (
              <li key={u.id} className={`flex flex-wrap items-center gap-3 rounded-2xl bg-white p-3 ring-1 ring-line ${u.is_active ? "" : "opacity-55"}`}>
                <Avatar name={u.display_name} size={42} />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-bold">{u.display_name} {u.id === me?.id && <span className="text-xs font-semibold text-ink-soft">(you)</span>}</p>
                  <p className="text-xs text-ink-soft">@{u.username} · since {fmtDate(u.created_at)}</p>
                </div>
                <select value={u.role} disabled={u.id === me?.id} onChange={(e) => change(u.id, { role: e.target.value as Role })}
                  className={`rounded-full px-3 py-1.5 text-xs font-bold outline-none ${ROLE_TINT[u.role]}`}>
                  {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                </select>
                <button disabled={u.id === me?.id} onClick={() => change(u.id, { is_active: !u.is_active })}
                  role="switch" aria-checked={u.is_active} aria-label={u.is_active ? "Deactivate" : "Activate"}
                  className={`relative h-7 w-12 rounded-full transition disabled:opacity-40 ${u.is_active ? "bg-mint-deep" : "bg-line"}`}>
                  <span className={`absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-all ${u.is_active ? "left-6" : "left-1"}`} />
                </button>
              </li>
            ))}
          </ul>
        </section>
        <NewUser onCreated={() => setVersion((v) => v + 1)} />
      </div>
    </>
  );
}

function NewUser({ onCreated }: { onCreated: () => void }) {
  const [f, setF] = useState({ username: "", display_name: "", role: "clinic_staff" as Role, password: "" });
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });

  async function create() {
    setBusy(true);
    setMsg(null);
    try {
      const u = await api.createUser(f);
      setMsg({ ok: true, text: `Created @${u.username}.` });
      setF({ username: "", display_name: "", role: "clinic_staff", password: "" });
      onCreated();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Couldn't create." });
    } finally { setBusy(false); }
  }

  const input = "mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm font-normal outline-none focus:ring-2 focus:ring-brand";
  return (
    <aside className="rise rounded-[var(--radius-card)] bg-ink p-6 text-white shadow-[var(--shadow-lift)]" style={{ animationDelay: "60ms" }}>
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-br from-brand to-coral"><UserPlus size={22} /></span>
      <h2 className="mt-4 text-lg font-bold">New account</h2>
      <div className="mt-4 grid gap-3 text-sm font-semibold [&_input]:text-ink [&_select]:text-ink">
        <label>Full name<input value={f.display_name} onChange={set("display_name")} className={input} /></label>
        <label>Username<input value={f.username} onChange={set("username")} className={input} autoComplete="off" /></label>
        <label>Temporary password<input value={f.password} onChange={set("password")} type="password" className={input} autoComplete="new-password" /></label>
        <label>Role
          <select value={f.role} onChange={set("role")} className={input}>
            {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </select>
        </label>
      </div>
      {msg && <p className={`mt-3 rounded-2xl px-4 py-2.5 text-sm ${msg.ok ? "bg-mint text-mint-deep" : "bg-peach text-peach-deep"}`}>{msg.text}</p>}
      <button onClick={create} disabled={busy || !f.username || !f.display_name || !f.password}
        className="mt-5 w-full rounded-full bg-white py-3 text-sm font-bold text-ink disabled:opacity-40">
        {busy ? "Creating…" : "Create account"}
      </button>
    </aside>
  );
}
