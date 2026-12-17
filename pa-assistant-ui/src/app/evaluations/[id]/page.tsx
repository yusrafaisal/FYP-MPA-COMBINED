import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import EvaluationView from "./EvaluationView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <EvaluationView />
      </AppShell>
    </Suspense>
  );
}
