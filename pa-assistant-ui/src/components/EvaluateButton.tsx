"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowUpRight, LoaderCircle } from "lucide-react";
import { api } from "@/lib/api";
import type { PaRequest } from "@/lib/types";

// How long the screen waits before saying it is slow, and before it stops waiting.
const SLOW_MS = 15_000;
const GIVE_UP_MS = 30_000;

type Phase = "idle" | "checking" | "failed";

/** Runs the chart check for one PA request while showing a "Checking…" screen, then opens the result.
 *  The screen can be cancelled, and it never waits forever. A request with no approved rule record cannot be checked. */
export function EvaluateButton({
  request, variant = "dark", label,
}: { request: PaRequest; variant?: "dark" | "light" | "small"; label?: string }) {
  const router = useRouter();
  const path = usePathname();
  const [phase, setPhase] = useState<Phase>("idle");
  const [slow, setSlow] = useState(false);
  const [message, setMessage] = useState("");
  const attempt = useRef(0); // bumped on every start and cancel, so a late answer from an old attempt is ignored

  useEffect(() => () => { attempt.current++; }, []);

  async function go() {
    const mine = ++attempt.current;
    setPhase("checking");
    setSlow(false);
    setMessage("");
    const slowTimer = setTimeout(() => { if (attempt.current === mine) setSlow(true); }, SLOW_MS);
    let giveUpTimer: ReturnType<typeof setTimeout> | undefined;
    const giveUp = new Promise<never>((_, reject) => {
      giveUpTimer = setTimeout(() => reject(new Error("TIMEOUT")), GIVE_UP_MS);
    });
    try {
      const e = await Promise.race([api.checkPaRequest(request.request_id), giveUp]);
      if (attempt.current !== mine) return; // cancelled meanwhile
      // From a result page, replace it so Back doesn't walk through old results.
      (path.startsWith("/evaluations") ? router.replace : router.push)(`/evaluations/${e.evaluation_id}`);
      // The old page stays alive behind the result (Next.js keeps it), so close the "Checking…" screen now.
      // Otherwise pressing Back shows it again.
      setPhase("idle");
      setSlow(false);
    } catch (err) {
      if (attempt.current !== mine) return;
      setMessage(err instanceof Error && err.message === "TIMEOUT"
        ? "The check didn't finish in time. It may still complete in the background, so reload the dashboard in a minute, or try again."
        : err instanceof Error ? err.message : "The check failed.");
      setPhase("failed");
    } finally {
      clearTimeout(slowTimer);
      clearTimeout(giveUpTimer);
    }
  }

  function close() {
    attempt.current++;
    setPhase("idle");
    setSlow(false);
  }

  if (!request.record_id) {
    return (
      <span title={`No approved rule record for ${request.drug} + ${request.payer}. The KB reviewer has been asked for one.`}
        className="inline-flex items-center rounded-full bg-slate-100 px-3 py-1.5 text-[11px] font-bold text-slate-500">
        No rule record exists yet
      </span>
    );
  }

  const cls = {
    dark: "rounded-full bg-ink px-5 py-3 text-sm font-bold text-white hover:bg-brand-dark",
    light: "rounded-full bg-white px-5 py-3 text-sm font-bold text-ink hover:bg-ink hover:text-white",
    small: "rounded-full bg-ink px-3.5 py-2 text-xs font-bold text-white hover:bg-brand-dark",
  }[variant];

  return (
    <>
      <button onClick={go} disabled={phase === "checking"} className={`inline-flex items-center justify-center gap-2 transition disabled:opacity-60 ${cls}`}>
        {label ?? (request.last_evaluation ? "Check again" : "Check chart")}
        <ArrowUpRight size={variant === "small" ? 14 : 16} />
      </button>
      {phase !== "idle" && createPortal(
        <Overlay request={request} phase={phase} slow={slow} message={message} onCancel={close} onRetry={go} />, document.body)}
    </>
  );
}

function Overlay({ request, phase, slow, message, onCancel, onRetry }: {
  request: PaRequest; phase: Phase; slow: boolean; message: string; onCancel: () => void; onRetry: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-ink/40 p-4 backdrop-blur-sm" role="dialog" aria-modal="true">
      <div className="card rise w-full max-w-sm p-7 text-center" aria-live="polite">
        {phase === "checking" ? (
          <>
            <LoaderCircle size={40} className="mx-auto animate-spin text-brand" />
            <p className="mt-5 text-lg font-extrabold">Checking…</p>
            <p className="mt-1 text-sm font-semibold">{request.patient.display_name}</p>
            <p className="text-sm text-ink-soft">against {request.drug} · {request.payer}</p>
            {slow && <p className="mt-4 text-xs text-ink-soft">This is taking longer than expected.</p>}
            <button onClick={onCancel} className="mt-5 rounded-full bg-canvas px-5 py-2.5 text-sm font-bold hover:bg-ink hover:text-white">Cancel</button>
          </>
        ) : (
          <>
            <p className="text-lg font-extrabold text-peach-deep">The check didn&apos;t finish</p>
            <p className="mt-2 text-sm text-ink-soft">{message}</p>
            <div className="mt-5 flex justify-center gap-2">
              <button onClick={onRetry} className="rounded-full bg-ink px-5 py-2.5 text-sm font-bold text-white hover:bg-brand-dark">Try again</button>
              <button onClick={onCancel} className="rounded-full bg-canvas px-5 py-2.5 text-sm font-bold hover:bg-ink hover:text-white">Close</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
