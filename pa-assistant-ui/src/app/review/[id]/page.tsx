import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import ReviewDetailView from "./ReviewDetailView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <ReviewDetailView />
      </AppShell>
    </Suspense>
  );
}
