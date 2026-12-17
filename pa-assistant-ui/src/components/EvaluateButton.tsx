"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowUpRight, LoaderCircle, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import type { PatientSummary } from "@/lib/types";

const STEPS = ["Reading the chart", "Loading the payer's rule record", "Checking each requirement", "Rolling up the result"];

/** Runs POST /evaluations, shows a short "checking" overlay, then opens the result. */
export function EvaluateButton({
  patient, variant = "dark", label,
}: { patient: PatientSummary; variant?: "dark" | "light" | "small"; label?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function go() {
    setBusy(true);
    setError("");
    try {
      const e = await api.createEvaluation(patient.patient_id);
      router.push(`/evaluations/${e.evaluation_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed");
      setBusy(false);
    }
  }

  if (!patient.record_id) {
    return (
      <span title={`No rule record on file for ${patient.requested_drug} + ${patient.payer}`}
        className="inline-flex items-center rounded-full bg-slate-100 px-3 py-1.5 text-[11px] font-bold text-slate-500">
        No policy on file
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
      <button onClick={go} disabled={busy} className={`inline-flex items-center justify-center gap-2 transition disabled:opacity-60 ${cls}`}>
        {label ?? (patient.last_evaluation ? "Re-check" : "Evaluate")}
        <ArrowUpRight size={variant === "small" ? 14 : 16} />
      </button>
      {error && <span className="text-xs text-peach-deep">{error}</span>}
      {busy && createPortal(<CheckingOverlay patient={patient} />, document.body)}
    </>
  );
}

function CheckingOverlay({ patient }: { patient: PatientSummary }) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setStep((s) => Math.min(s + 1, STEPS.length - 1)), 380);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-ink/40 p-4 backdrop-blur-sm">
      <div className="card rise w-full max-w-sm p-7 text-center">
        <span className="mx-auto grid h-16 w-16 place-items-center rounded-3xl bg-gradient-to-br from-brand to-coral text-white">
          <Sparkles size={28} />
        </span>
        <p className="mt-5 text-lg font-extrabold">Checking {patient.display_name}</p>
        <p className="text-sm text-ink-soft">against {patient.requested_drug} · {patient.payer}</p>
        <ul className="mt-6 space-y-2.5 text-left text-sm">
          {STEPS.map((s, i) => (
            <li key={s} className={`flex items-center gap-2.5 transition ${i <= step ? "text-ink" : "text-ink-soft/40"}`}>
              {i < step ? <span className="grid h-5 w-5 place-items-center rounded-full bg-mint text-[10px] font-bold text-mint-deep">✓</span>
                : i === step ? <LoaderCircle size={20} className="animate-spin text-brand" />
                : <span className="h-5 w-5 rounded-full border-2 border-line" />}
              {s}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
