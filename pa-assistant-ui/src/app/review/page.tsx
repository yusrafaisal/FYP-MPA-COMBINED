import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import ReviewQueueView from "./ReviewQueueView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <ReviewQueueView />
      </AppShell>
    </Suspense>
  );
}
