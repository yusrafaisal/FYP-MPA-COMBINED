"use client";

import { useState } from "react";
import { createPortal } from "react-dom";
import { CircleCheck, FilePlus2, TriangleAlert, X } from "lucide-react";
import { api } from "@/lib/api";
import { PAYERS, payerChoice } from "@/lib/labels";
import type { PaRequest, RequestPatient } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

/** Admin: make a PA request for one patient. Asks for the insurer and the drug. If no approved rule record exists for
 *  that drug and insurer, the request is still saved and the KB reviewer sees it in "Policies requested". */
export function GenerateRequest({ patient, onDone }: { patient: RequestPatient; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const options = useLoad(() => (open ? api.paOptions() : Promise.resolve(null)), [open]);
  const payers = options.data?.payers ?? PAYERS;
  const [payer, setPayer] = useState("");
  const [drug, setDrug] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [made, setMade] = useState<PaRequest | null>(null);

  // Start from what the chart says, so the usual case is one click.
  function start() {
    setPayer(payerChoice(patient.payer, patient.plan_type, PAYERS));
    setDrug(patient.requested_drug && patient.requested_drug !== "No drug" ? patient.requested_drug : "");
    setOpen(true);
  }

  const close = () => { setOpen(false); setError(""); setMade(null); };

  async function send() {
    if (!drug.trim() || !payer) return;
    setBusy(true);
    setError("");
    try {
      setMade(await api.createPaRequest({ patient_id: patient.patient_id, drug: drug.trim(), payer }));
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not generate the request.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button onClick={start}
        className="inline-flex items-center gap-2 rounded-full bg-ink px-3.5 py-2 text-xs font-bold text-white hover:bg-brand-dark">
        <FilePlus2 size={14} /> Generate request
      </button>
      {open && createPortal(
        <div className="fixed inset-0 z-50 grid place-items-center bg-ink/40 p-4 backdrop-blur-sm" onClick={close}>
          <div className="card rise w-full max-w-lg p-7" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between">
              <div>
                <h2 className="text-xl font-extrabold">Generate a PA request</h2>
                <p className="mt-1 text-sm text-ink-soft">For {patient.display_name}. Clinic staff will see it on their dashboard.</p>
              </div>
              <button onClick={close} aria-label="Close" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-canvas"><X size={16} /></button>
            </div>

            {!made && (
              <>
                <div className="mt-5 grid gap-4 sm:grid-cols-2">
                  <label className="text-sm font-semibold">Insurer
                    <select value={payer} onChange={(e) => setPayer(e.target.value)}
                      className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-brand">
                      {payers.map((p) => <option key={p}>{p}</option>)}
                    </select>
                  </label>
                  <label className="text-sm font-semibold">Drug
                    <input value={drug} onChange={(e) => setDrug(e.target.value)} list="pa-drugs" placeholder="Pick or type a drug"
                      className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm font-normal outline-none focus:ring-2 focus:ring-brand" />
                    <datalist id="pa-drugs">{(options.data?.drugs ?? []).map((d) => <option key={d} value={d} />)}</datalist>
                  </label>
                </div>
                {error && <p className="mt-4 flex gap-2 rounded-2xl bg-peach px-4 py-3 text-sm text-peach-deep"><TriangleAlert size={18} className="shrink-0" /> {error}</p>}
                <div className="mt-5 flex gap-2">
                  <button onClick={send} disabled={busy || !drug.trim() || !payer}
                    className="rounded-full bg-ink px-5 py-3 text-sm font-bold text-white disabled:opacity-40">{busy ? "Generating…" : "Generate request"}</button>
                  <button onClick={close} className="rounded-full bg-canvas px-5 py-3 text-sm font-bold">Cancel</button>
                </div>
              </>
            )}

            {made && (
              <div className="mt-5">
                <p className={`flex items-start gap-2 rounded-2xl px-4 py-3 text-sm font-bold ${made.record_id ? "bg-mint text-mint-deep" : "bg-butter text-butter-deep"}`}>
                  {made.record_id ? <CircleCheck size={18} className="shrink-0" /> : <TriangleAlert size={18} className="shrink-0" />}
                  {made.record_id
                    ? `Request created for ${made.drug} with ${made.payer}. Clinic staff can check the chart now.`
                    : `Request created. No approved rule record exists yet for ${made.drug} with ${made.payer}, so the KB reviewer has been asked for one. Clinic staff can check the chart once it is approved.`}
                </p>
                <button onClick={close} className="mt-5 rounded-full bg-ink px-5 py-3 text-sm font-bold text-white">Done</button>
              </div>
            )}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
