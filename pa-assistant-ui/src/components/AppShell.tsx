"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo } from "react";
import { ArrowLeft, ClipboardCheck, Inbox, LayoutDashboard, LogOut, ScrollText, ShieldCheck, Upload, UserCog, Users } from "lucide-react";
import { LANDING, ROLE_LABEL, ROLE_PAGES, useAuth } from "@/lib/auth";
import { USING_MOCK } from "@/lib/api";
import { Avatar } from "./ui";

const NAV = [
  { href: "/home", label: "Dashboard", icon: LayoutDashboard },
  { href: "/patients", label: "Patients", icon: Users },
  { href: "/review", label: "Review queue", icon: Inbox },
  { href: "/rule-records", label: "Rule records", icon: ClipboardCheck },
  { href: "/upload", label: "Upload policy", icon: Upload },
  { href: "/users", label: "Users", icon: UserCog },
  { href: "/audit", label: "Audit log", icon: ScrollText },
];

export function Logo({ dark = false }: { dark?: boolean }) {
  return (
    <span className="flex items-center gap-2.5">
      <span className="grid h-11 w-11 place-items-center rounded-2xl bg-gradient-to-br from-brand to-coral text-white shadow-[var(--shadow-lift)]">
        <ShieldCheck size={22} strokeWidth={2.4} />
      </span>
      <span className={`leading-tight ${dark ? "text-white" : ""}`}>
        <span className="block text-[15px] font-extrabold tracking-tight">PA Assistant</span>
        <span className={`block text-[11px] font-medium ${dark ? "text-white/60" : "text-ink-soft"}`}>Policy matching</span>
      </span>
    </span>
  );
}

/** Goes back to the screen you came from; with nothing to go back to, to the role's home page. */
function BackButton({ fallback }: { fallback: string }) {
  const router = useRouter();
  return (
    <button onClick={() => (window.history.length > 1 ? router.back() : router.push(fallback))}
      className="rise mb-5 inline-flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold shadow-[var(--shadow-soft)] hover:bg-ink hover:text-white">
      <ArrowLeft size={16} /> Back
    </button>
  );
}

/** Page frame: top bar, login check, role check, Back button. */
export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, ready, logout } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const section = "/" + (path.split("/")[1] ?? "");
  const allowed = useMemo(() => (user ? ROLE_PAGES[user.role] : []), [user]);

  useEffect(() => {
    if (ready && !user) router.replace("/login");
    // "/home" is the clinic staff landing page; other roles go to their own
    else if (user && section === "/home" && !allowed.includes("/home")) router.replace(LANDING[user.role]);
  }, [ready, user, router, section, allowed]);

  if (!ready || !user || (section === "/home" && !allowed.includes("/home"))) {
    return <div className="grid min-h-screen place-items-center text-ink-soft">Loading…</div>;
  }

  return (
    <div className="mx-auto max-w-[1360px] px-4 pb-16 pt-5 sm:px-8">
      <header className="mb-8 flex flex-wrap items-center gap-4">
        <Link href={LANDING[user.role]}><Logo /></Link>
        <nav className="order-3 flex w-full gap-1.5 overflow-x-auto rounded-full bg-white/70 p-1.5 shadow-[var(--shadow-soft)] backdrop-blur md:order-none md:ml-6 md:w-auto">
          {NAV.filter((n) => allowed.includes(n.href)).map(({ href, label, icon: Icon }) => {
            const active = section === href || (href === "/patients" && section === "/evaluations");
            return (
              <Link key={href} href={href}
                className={`flex items-center gap-2 whitespace-nowrap rounded-full px-4 py-2 text-sm font-semibold transition ${
                  active ? "bg-ink text-white shadow-md" : "text-ink-soft hover:bg-canvas hover:text-ink"}`}>
                <Icon size={16} /> {label}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          {USING_MOCK && (
            <span className="hidden rounded-full bg-butter px-3 py-1 text-xs font-semibold text-butter-deep sm:inline">
              Sample data
            </span>
          )}
          <div className="flex items-center gap-2.5 rounded-full bg-white py-1.5 pl-1.5 pr-4 shadow-[var(--shadow-soft)]">
            <Avatar name={user.display_name} size={34} />
            <span className="leading-tight">
              <span className="block text-sm font-bold">{user.display_name}</span>
              <span className="block text-[11px] text-ink-soft">{ROLE_LABEL[user.role]}</span>
            </span>
          </div>
          <button
            aria-label="Log out" title="Log out"
            // A full page load makes sure nothing from the last user is left behind, so any role can sign in next.
            onClick={async () => { await logout(); window.location.replace("/login"); }}
            className="grid h-11 w-11 place-items-center rounded-full bg-white shadow-[var(--shadow-soft)] transition hover:bg-ink hover:text-white"
          >
            <LogOut size={18} />
          </button>
        </div>
      </header>

      {allowed.includes(section) && path !== LANDING[user.role] && <BackButton fallback={LANDING[user.role]} />}
      {allowed.includes(section) ? children : (
        <div className="card mx-auto max-w-md p-10 text-center">
          <p className="text-lg font-bold">This page isn&apos;t part of your role</p>
          <p className="mt-2 text-sm text-ink-soft">You&apos;re signed in as {ROLE_LABEL[user.role]}.</p>
          <Link href={LANDING[user.role]} className="mt-6 inline-block rounded-full bg-ink px-5 py-2.5 text-sm font-semibold text-white">Back to my home page</Link>
        </div>
      )}
    </div>
  );
}
