"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CircleCheck, CircleX, FileUp, LoaderCircle, Sparkles } from "lucide-react";
import { USING_MOCK, api } from "@/lib/api";
import { PAYERS } from "@/lib/labels";
import type { Run } from "@/lib/types";

/** KB reviewer: upload a payer PDF. The ONLY action in the app that runs the extractor (OpenAI credits). */
export default function UploadView() {
  // "Policies requested" on the dashboard opens this page as /upload?payer=...&drug=... so the form starts filled in.
  const params = useSearchParams();
  const askedPayer = params.get("payer") ?? "";
  const [file, setFile] = useState<File | null>(null);
  const [payer, setPayer] = useState(PAYERS.includes(askedPayer) ? askedPayer : PAYERS[0]);
  const [drug, setDrug] = useState(params.get("drug") ?? "");
  const [runId, setRunId] = useState<string | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  // Poll the run every 2 seconds until it finishes (contracts/api.md)
  useEffect(() => {
    if (!runId) return;
    let live = true;
    const tick = async () => {
      try {
        const r = await api.getRun(runId);
        if (!live) return;
        setRun(r);
        if (r.status === "queued" || r.status === "running") setTimeout(tick, 2000);
      } catch (e) { if (live) setError(e instanceof Error ? e.message : "Lost track of the run."); }
    };
    tick();
    return () => { live = false; };
  }, [runId]);

  async function upload() {
    if (!file || !drug.trim()) return;
    setBusy(true);
    setError("");
    setRun(null);
    try {
      const { run_id } = await api.uploadPolicy(file, payer, drug.trim());
      setRunId(run_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  const running = run && (run.status === "queued" || run.status === "running");

  return (
    <>
      <div className="rise mb-6">
        <h1 className="text-4xl font-extrabold tracking-tight">Upload a policy</h1>
      </div>

      <div className={`grid items-start gap-5 ${run || busy ? "lg:grid-cols-[1fr_400px]" : ""}`}>
        <section className="card rise p-6">
          <button onClick={() => input.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) setFile(f); }}
            className="dotted grid w-full place-items-center rounded-3xl border-2 border-dashed border-line p-10 text-center transition hover:border-brand">
            <span className="grid h-16 w-16 place-items-center rounded-3xl bg-gradient-to-br from-brand to-coral text-white"><FileUp size={28} /></span>
            <span className="mt-4 block font-bold">{file ? file.name : "Drop a policy PDF or click to choose"}</span>
            <span className="mt-1 block text-xs text-ink-soft">{file ? `${(file.size / 1024).toFixed(0)} KB` : "PDF only"}</span>
          </button>
          <input ref={input} type="file" accept="application/pdf" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />

          <div className="mt-5 grid gap-4 sm:grid-cols-2">
            <label className="text-sm font-semibold">Insurer
              <select value={payer} onChange={(e) => setPayer(e.target.value)} className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-brand">
                {PAYERS.map((p) => <option key={p}>{p}</option>)}
              </select>
            </label>
            <label className="text-sm font-semibold">Drug
              <input value={drug} onChange={(e) => setDrug(e.target.value)} placeholder="e.g. Dupixent"
                className="mt-1.5 w-full rounded-2xl bg-canvas px-4 py-3 text-sm font-normal outline-none focus:ring-2 focus:ring-brand" />
            </label>
          </div>

          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button onClick={upload} disabled={!file || !drug.trim() || busy || !!running}
              className="inline-flex items-center gap-2 rounded-full bg-ink px-6 py-3 text-sm font-bold text-white disabled:opacity-40">
              <Sparkles size={16} /> {busy ? "Uploading…" : "Upload and extract"}
            </button>
            <p className="text-xs text-ink-soft">
              {USING_MOCK ? "Sample mode: nothing is sent and no AI credits are used." : "This runs the extractor and uses OpenAI credits."}
            </p>
          </div>
          {error && <p className="mt-4 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{error}</p>}
        </section>

        {(run || busy) && <aside className="card rise p-6" style={{ animationDelay: "60ms" }}>
          <h2 className="text-lg font-bold">Progress</h2>
          {!run && <p className="mt-2 text-sm text-ink-soft">Starting…</p>}
          {run && (
            <div className="mt-4">
              <div className="flex items-center gap-2 text-sm font-bold">
                {running && <LoaderCircle size={18} className="animate-spin text-brand" />}
                {run.status === "done" && <CircleCheck size={18} className="text-mint-deep" />}
                {run.status === "failed" && <CircleX size={18} className="text-peach-deep" />}
                <span className="capitalize">{run.status}</span>
                <span className="ml-auto">{run.progress}%</span>
              </div>
              <div className="mt-3 h-3 overflow-hidden rounded-full bg-canvas">
                <div className={`h-full rounded-full transition-all duration-700 ${run.status === "failed" ? "bg-peach-deep" : "bg-gradient-to-r from-brand to-coral"}`}
                  style={{ width: `${run.progress}%` }} />
              </div>
              <p className="mt-3 text-sm text-ink-soft">{run.step}</p>
              {run.error && <p className="mt-3 rounded-2xl bg-peach px-4 py-2.5 text-sm text-peach-deep">{run.error}</p>}
              {run.status === "done" && run.record_id && (
                <Link href={`/rule-records/${run.record_id}`} className="mt-4 inline-block rounded-full bg-mint-deep px-5 py-3 text-sm font-bold text-white">
                  Open the draft record
                </Link>
              )}
            </div>
          )}
        </aside>}
      </div>
    </>
  );
}
