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

export function StatTile({
  label, value, unit, icon: Icon, tint, deep, children, delay = 0,
}: {
  label: string; value: string | number; unit?: string; icon: LucideIcon; tint: string; deep: string;
  children?: React.ReactNode; delay?: number;
}) {
  return (
    <div className="card rise flex flex-col justify-between gap-3 p-5" style={{ animationDelay: `${delay}ms` }}>
      <div className="flex items-start justify-between">
        <span className="text-sm font-medium text-ink-soft">{label}</span>
        <span className={`grid h-9 w-9 place-items-center rounded-xl ${tint} ${deep}`}>
          <Icon size={18} />
        </span>
      </div>
      {children}
      <div className="flex items-baseline gap-1.5">
        <span className="text-3xl font-bold tracking-tight">{value}</span>
        {unit && <span className="text-sm text-ink-soft">{unit}</span>}
      </div>
    </div>
  );
}

/** Small wavy line for stat tiles (decorative). */
export function Sparkline({ points, color }: { points: number[]; color: string }) {
  const w = 160, h = 40, max = Math.max(...points), min = Math.min(...points);
  const xy = points.map((p, i) => [(i / (points.length - 1)) * w, h - ((p - min) / (max - min || 1)) * (h - 6) - 3]);
  let d = `M ${xy[0][0]} ${xy[0][1]}`;
  for (let i = 1; i < xy.length; i++) {
    const [x0, y0] = xy[i - 1], [x1, y1] = xy[i], cx = (x0 + x1) / 2;
    d += ` C ${cx} ${y0}, ${cx} ${y1}, ${x1} ${y1}`;
  }
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-10 w-full" aria-hidden>
      <path d={d} fill="none" stroke={color} strokeWidth={2.5} strokeLinecap="round" />
    </svg>
  );
}

/** Row of little bars (decorative). */
export function MiniBars({ values, color }: { values: number[]; color: string }) {
  const max = Math.max(...values);
  return (
    <div className="flex h-10 items-end gap-1" aria-hidden>
      {values.map((v, i) => (
        <span key={i} className="w-full rounded-full" style={{ height: `${(v / max) * 100}%`, background: color, opacity: 0.35 + (0.65 * i) / values.length }} />
      ))}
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
