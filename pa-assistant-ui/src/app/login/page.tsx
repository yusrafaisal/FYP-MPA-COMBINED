"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowUpRight, Eye, EyeOff, Lock, User as UserIcon } from "lucide-react";
import { Logo } from "@/components/AppShell";
import { Avatar } from "@/components/ui";
import { DEMO_USERS, USING_MOCK, resetMockData } from "@/lib/api";
import { LANDING, ROLE_LABEL, useAuth } from "@/lib/auth";
import { LABELS, LABEL_ORDER } from "@/lib/labels";

const ROLE_TINT = {
  clinic_staff: "bg-mint",
  kb_reviewer: "bg-lavender",
  admin: "bg-peach",
} as const;

export default function LoginPage() {
  const { login, user, ready } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(u = username, p = password) {
    setBusy(true);
    setError("");
    try {
      const me = await login(u, p);
      // A full page load, so nothing from the previous user (any role) is carried over.
      window.location.replace(LANDING[me.role]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't sign in.");
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto grid min-h-screen max-w-[1240px] gap-6 p-4 sm:p-8 lg:grid-cols-[1.1fr_1fr]">
      {/* Left: brand panel */}
      <section className="relative hidden overflow-hidden rounded-[2.25rem] bg-ink p-10 text-white lg:flex lg:flex-col">
        <Logo dark />
        <div className="relative z-10 mt-auto max-w-md">
          <h1 className="text-[2.6rem] font-extrabold leading-[1.08] tracking-tight">
            Match every chart to every policy,{" "}
            <span className="bg-gradient-to-r from-[#b9adff] to-coral bg-clip-text text-transparent">before the payer does.</span>
          </h1>
          <p className="mt-4 text-white/70">
            Upload a payer policy, check a patient&apos;s chart against it, and see exactly what&apos;s missing before you submit.
          </p>
          <div className="mt-8 flex flex-wrap gap-2">
            {LABEL_ORDER.map((r) => {
              const Icon = LABELS[r].icon;
              return (
                <span key={r} className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1.5 text-xs font-semibold">
                  <Icon size={14} style={{ color: LABELS[r].hex }} /> {r}
                </span>
              );
            })}
          </div>
        </div>
        <PolicyArt />
      </section>

      {/* Right: form */}
      <section className="flex flex-col justify-center">
        <div className="mx-auto w-full max-w-md">
          <div className="mb-8 lg:hidden"><Logo /></div>
          <h2 className="text-3xl font-extrabold tracking-tight">Welcome back 👋</h2>
          <p className="mt-2 text-ink-soft">Sign in to pick up where your team left off.</p>
          {ready && user && (
            <p className="mt-4 rounded-2xl bg-lavender px-4 py-3 text-sm">
              You&apos;re signed in as <b>{user.display_name}</b> ({ROLE_LABEL[user.role]}). Sign in below to switch user, or{" "}
              <Link href={LANDING[user.role]} className="font-semibold underline">continue</Link>.
            </p>
          )}

          <form className="mt-8 space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <label className="block">
              <span className="text-sm font-semibold">Username</span>
              <span className="mt-1.5 flex items-center gap-3 rounded-2xl bg-white px-4 py-3.5 shadow-[var(--shadow-soft)] focus-within:ring-2 focus-within:ring-brand">
                <UserIcon size={18} className="text-ink-soft" />
                <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username"
                  className="w-full bg-transparent outline-none" placeholder="e.g. ayesha" />
              </span>
            </label>
            <label className="block">
              <span className="text-sm font-semibold">Password</span>
              <span className="mt-1.5 flex items-center gap-3 rounded-2xl bg-white px-4 py-3.5 shadow-[var(--shadow-soft)] focus-within:ring-2 focus-within:ring-brand">
                <Lock size={18} className="text-ink-soft" />
                <input value={password} onChange={(e) => setPassword(e.target.value)} type={show ? "text" : "password"}
                  autoComplete="current-password" className="w-full bg-transparent outline-none" placeholder="••••••••" />
                <button type="button" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"} className="text-ink-soft">
                  {show ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </span>
            </label>
            {error && <p className="rounded-2xl bg-peach px-4 py-3 text-sm font-medium text-peach-deep">{error}</p>}
            <button disabled={busy || !username || !password}
              className="flex w-full items-center justify-center gap-2 rounded-2xl bg-ink py-4 font-bold text-white transition hover:bg-brand-dark disabled:opacity-40">
              {busy ? "Signing in…" : "Sign in"} <ArrowUpRight size={18} />
            </button>
          </form>

          {USING_MOCK && (
            <div className="mt-10">
              <p className="mb-3 text-xs font-bold uppercase tracking-wider text-ink-soft">Demo accounts · one click</p>
              <div className="grid gap-2.5">
                {DEMO_USERS.map((u) => (
                  <button key={u.id} disabled={busy} onClick={() => submit(u.username, u.password)}
                    className="group flex items-center gap-3 rounded-2xl bg-white p-3 text-left shadow-[var(--shadow-soft)] transition hover:-translate-y-0.5 hover:shadow-[var(--shadow-lift)]">
                    <Avatar name={u.display_name} size={42} />
                    <span className="flex-1 leading-tight">
                      <span className="block text-sm font-bold">{u.display_name}</span>
                      <span className="block text-xs text-ink-soft">{u.blurb}</span>
                    </span>
                    <span className={`rounded-full px-2.5 py-1 text-[11px] font-bold ${ROLE_TINT[u.role]}`}>{ROLE_LABEL[u.role]}</span>
                  </button>
                ))}
              </div>
              <p className="mt-4 text-xs text-ink-soft">
                Password for all three: <code className="rounded bg-white px-1.5 py-0.5">demo123</code> ·{" "}
                <button className="underline" onClick={() => { resetMockData(); setError(""); }}>reset demo data</button>
              </p>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}

/** Decorative illustration: a policy card being matched to a chart card. */
function PolicyArt() {
  return (
    <svg viewBox="0 0 420 300" className="pointer-events-none absolute -right-6 top-[22%] w-[min(78%,480px)] opacity-95" aria-hidden>
      <defs>
        <linearGradient id="g1" x1="0" x2="1"><stop offset="0" stopColor="#7c6cf0" /><stop offset="1" stopColor="#ff7a59" /></linearGradient>
      </defs>
      <circle cx="300" cy="120" r="110" fill="url(#g1)" opacity="0.18" />
      <g transform="rotate(-8 150 150)">
        <rect x="60" y="40" width="170" height="210" rx="22" fill="#ffffff" opacity="0.95" />
        <rect x="82" y="66" width="90" height="10" rx="5" fill="#1d1a3a" opacity="0.8" />
        {[0, 1, 2, 3].map((i) => (
          <g key={i} transform={`translate(82 ${100 + i * 34})`}>
            <circle cx="9" cy="9" r="9" fill={["#1f9d6b", "#1f9d6b", "#e0a82e", "#7c6cf0"][i]} />
            <rect x="26" y="4" width={[100, 80, 110, 70][i]} height="10" rx="5" fill="#e7e3f5" />
          </g>
        ))}
      </g>
      <g transform="rotate(7 310 170)">
        <rect x="230" y="70" width="150" height="190" rx="22" fill="#cdf3e1" />
        <rect x="252" y="96" width="70" height="10" rx="5" fill="#1f9d6b" />
        <path d="M262 170 l22 22 l44 -52" fill="none" stroke="#1f9d6b" strokeWidth="12" strokeLinecap="round" strokeLinejoin="round" />
        <rect x="252" y="222" width="100" height="10" rx="5" fill="#1f9d6b" opacity="0.4" />
      </g>
      <circle cx="232" cy="64" r="22" fill="#ff7a59" />
      <path d="M223 64 l6 6 l12 -12" fill="none" stroke="white" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
