import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import RuleRecordView from "./RuleRecordView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <RuleRecordView />
      </AppShell>
    </Suspense>
  );
}
