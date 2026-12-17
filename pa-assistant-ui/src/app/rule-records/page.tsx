import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import RuleRecordsView from "./RuleRecordsView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <RuleRecordsView />
      </AppShell>
    </Suspense>
  );
}
