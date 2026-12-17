import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import PatientsView from "./PatientsView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <PatientsView />
      </AppShell>
    </Suspense>
  );
}
