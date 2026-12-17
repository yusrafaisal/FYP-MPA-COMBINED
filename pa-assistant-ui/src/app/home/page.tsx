import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import HomeView from "./HomeView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <HomeView />
      </AppShell>
    </Suspense>
  );
}
