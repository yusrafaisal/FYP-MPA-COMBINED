"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { CircleCheck, FileJson, TriangleAlert, X } from "lucide-react";
import { api } from "@/lib/api";
import type { ImportResult } from "@/lib/types";
import { Avatar, PayerChip } from "./ui";

/** Clinic staff: upload one patient's FHIR bundle (.json). The app reads the
 *  diagnosis, the requested drug and the insurer, and picks the matching policy. */
export function ImportPatient({ onImported }: { onImported: () => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function send(file: File) {
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const r = await api.importPatient(file);
      setResult(r);
      onImported();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  }

  const close = () => { setOpen(false); setError(""); setResult(null); };

  return (
    <>
      <button onClick={() => setOpen(true)} className="inline-flex items-center gap-2 rounded-full bg-ink px-5 py-3 text-sm font-bold text-white hover:bg-brand-dark">
        <FileJson size={16} /> Import patient
      </button>
      {open && createPortal(
        <div className="fixed inset-0 z-50 grid place-items-center bg-ink/40 p-4 backdrop-blur-sm" onClick={close}>
          <div className="card rise w-full max-w-lg p-7" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between">
              <div>
                <h2 className="text-xl font-extrabold">Import a patient</h2>
                <p className="mt-1 text-sm text-ink-soft">One FHIR JSON file (from Synthea). We read the diagnosis, the requested drug and the insurer, then pick the payer&apos;s policy.</p>
              </div>
              <button onClick={close} aria-label="Close" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-canvas"><X size={16} /></button>
            </div>

            {!result && (
              <button onClick={() => input.current?.click()} disabled={busy}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) send(f); }}
                className="dotted mt-5 grid w-full place-items-center rounded-3xl border-2 border-dashed border-line p-8 text-center transition hover:border-brand">
                <span className="grid h-14 w-14 place-items-center rounded-3xl bg-gradient-to-br from-brand to-coral text-white"><FileJson size={24} /></span>
                <span className="mt-3 block font-bold">{busy ? "Reading the file…" : "Drop a .json file or click to choose"}</span>
              </button>
            )}
            <input ref={input} type="file" accept="application/json,.json" className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) send(f); e.target.value = ""; }} />

            {error && <p className="mt-4 flex gap-2 rounded-2xl bg-peach px-4 py-3 text-sm text-peach-deep"><TriangleAlert size={18} className="shrink-0" /> {error}</p>}

            {result && (
              <div className="mt-5">
                <div className="flex items-center gap-3 rounded-3xl bg-canvas p-4">
                  <Avatar name={result.patient.display_name} size={48} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-extrabold">{result.patient.display_name}</p>
                    <p className="text-xs text-ink-soft">{result.patient.age} y · {result.patient.sex} · {result.patient.icd10}</p>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-extrabold">{result.patient.requested_drug}</p>
                    <PayerChip payer={result.patient.payer} plan={result.patient.plan_type} />
                  </div>
                </div>
                <p className={`mt-3 flex items-center gap-2 rounded-2xl px-4 py-3 text-sm font-bold ${result.patient.record_id ? "bg-mint text-mint-deep" : "bg-butter text-butter-deep"}`}>
                  {result.patient.record_id ? <CircleCheck size={18} /> : <TriangleAlert size={18} />}
                  {result.patient.record_id ? `Matched to ${result.patient.record_id}` : "No policy on file for this drug and insurer"}
                </p>
                <ul className="mt-3 space-y-1.5 text-xs text-ink-soft">
                  {result.notes.map((n) => <li key={n}>• {n}</li>)}
                </ul>
                <div className="mt-5 flex gap-2">
                  <button onClick={close} className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white">Done</button>
                  <button onClick={() => { setResult(null); input.current?.click(); }} className="rounded-full bg-canvas px-5 py-3 text-sm font-bold">Import another</button>
                </div>
              </div>
            )}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
