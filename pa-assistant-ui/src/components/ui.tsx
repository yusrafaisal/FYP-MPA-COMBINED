import Link from "next/link";
import { ArrowUpRight, type LucideIcon } from "lucide-react";
import { LABELS, avatarTint, initials, verdict } from "@/lib/labels";
import type { EvaluationSummary, SdsResult } from "@/lib/types";

export function ResultBadge({ result, size = "md" }: { result: SdsResult; size?: "sm" | "md" }) {
  const l = LABELS[result];
  const Icon = l.icon;
  return (
    <span
      title={l.meaning}
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-full font-semibold ring-1 ${l.bg} ${l.fg} ${l.ring} ${
        size === "sm" ? "px-2 py-0.5 text-[11px]" : "px-3 py-1 text-xs"}`}
    >
      <Icon size={size === "sm" ? 12 : 14} strokeWidth={2.5} />
      {l.text}
    </span>
  );
}

export function Avatar({ name, size = 40 }: { name: string; size?: number }) {
  return (
    <span
      style={{ width: size, height: size, fontSize: size * 0.36 }}
      className={`inline-grid shrink-0 place-items-center rounded-2xl font-bold ${avatarTint(name)}`}
    >
      {initials(name)}
    </span>
  );
}

const PAYER_DOT: Record<string, string> = {
  UnitedHealthcare: "bg-sky-deep",
  Cigna: "bg-mint-deep",
  Humana: "bg-butter-deep",
};
export function PayerChip({ payer, plan }: { payer: string; plan?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-canvas px-2.5 py-1 text-xs font-medium text-ink-soft">
      <span className={`h-2 w-2 rounded-full ${PAYER_DOT[payer] ?? "bg-coral"}`} />
      {payer}
      {plan && <span className="text-ink-soft/60">· {plan}</span>}
    </span>
  );
}

export function CornerLink({ href, label }: { href: string; label: string }) {
  return (
    <Link
      href={href}
      aria-label={label}
      className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-canvas text-ink transition hover:bg-ink hover:text-white"
    >
      <ArrowUpRight size={18} />
    </Link>
  );
}

/** Number tile. With `href` the whole tile is a link (the dashboard tiles open a filtered Patients list). */
export function StatTile({
  label, value, unit, icon: Icon, tint, deep, href, delay = 0,
}: {
  label: string; value: string | number; unit?: string; icon: LucideIcon; tint: string; deep: string;
  href?: string; delay?: number;
}) {
  const body = (
    <>
      <div className="flex items-start justify-between">
        <span className="text-sm font-medium text-ink-soft">{label}</span>
        <span className={`grid h-9 w-9 place-items-center rounded-xl ${tint} ${deep}`}>
          <Icon size={18} />
        </span>
      </div>
      <div className="flex items-baseline gap-1.5">
        <span className="text-3xl font-bold tracking-tight">{value}</span>
        {unit && <span className="text-sm text-ink-soft">{unit}</span>}
      </div>
    </>
  );
  const cls = "card rise flex flex-col justify-between gap-6 p-5";
  return href ? (
    <Link href={href} className={`${cls} transition hover:-translate-y-0.5 hover:shadow-[var(--shadow-lift)]`} style={{ animationDelay: `${delay}ms` }}>
      {body}
    </Link>
  ) : (
    <div className={cls} style={{ animationDelay: `${delay}ms` }}>{body}</div>
  );
}

/** A page that failed to load: says what failed, and offers Try again and a way back. */
export function LoadError({ message, onRetry, back }: { message: string; onRetry?: () => void; back?: { href: string; label: string } }) {
  return (
    <div className="card p-6">
      <p className="font-bold text-peach-deep">Couldn&apos;t load this page</p>
      <p className="mt-1 text-sm text-ink-soft">{message}</p>
      <div className="mt-4 flex flex-wrap gap-2">
        {onRetry && <button onClick={onRetry} className="rounded-full bg-ink px-4 py-2 text-xs font-bold text-white hover:bg-brand-dark">Try again</button>}
        {back && <Link href={back.href} className="rounded-full bg-canvas px-4 py-2 text-xs font-bold hover:bg-ink hover:text-white">{back.label}</Link>}
      </div>
    </div>
  );
}

/** Donut with one segment per value. */
export function Ring({
  segments, size = 120, stroke = 14, children,
}: { segments: { value: number; color: string }[]; size?: number; stroke?: number; children?: React.ReactNode }) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r, total = segments.reduce((s, x) => s + x.value, 0) || 1;
  const gap = segments.filter((s) => s.value > 0).length > 1 ? 4 : 0;
  const live = segments.filter((s) => s.value > 0);
  const starts = live.map((_, i) => live.slice(0, i).reduce((a, s) => a + (s.value / total) * c, 0));
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#efecf8" strokeWidth={stroke} />
        {live.map((s, i) => {
          const len = Math.max((s.value / total) * c - gap, 1);
          return (
            <circle key={i} cx={size / 2} cy={size / 2} r={r} fill="none" stroke={s.color} strokeWidth={stroke}
              strokeLinecap="round" strokeDasharray={`${len} ${c}`} strokeDashoffset={-starts[i]}
              className="ring-seg" style={{ ["--len" as string]: `${len}`, animationDelay: `${i * 120}ms` }} />
          );
        })}
      </svg>
      <div className="absolute inset-0 grid place-items-center text-center">{children}</div>
    </div>
  );
}

export function SampleDataNote() {
  return (
    <span className="rounded-full bg-butter px-3 py-1 text-xs font-semibold text-butter-deep">
      Sample data
    </span>
  );
}

const TONE = {
  mint: "bg-mint text-mint-deep", peach: "bg-peach text-peach-deep", butter: "bg-butter text-butter-deep",
  lavender: "bg-lavender text-lavender-deep", sky: "bg-sky text-sky-deep",
};
/** One-glance status of a patient's last evaluation, from both overall answers. */
export function StatusPill({ e }: { e: EvaluationSummary }) {
  const v = verdict(e.root_result, e.root_result_if_attested);
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-bold ${TONE[v.tone]}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {v.short}
    </span>
  );
}
