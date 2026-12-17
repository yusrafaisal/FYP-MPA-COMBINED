import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import AuditView from "./AuditView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <AuditView />
      </AppShell>
    </Suspense>
  );
}
