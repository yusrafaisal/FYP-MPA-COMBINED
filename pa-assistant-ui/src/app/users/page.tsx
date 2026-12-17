import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import UsersView from "./UsersView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <UsersView />
      </AppShell>
    </Suspense>
  );
}
