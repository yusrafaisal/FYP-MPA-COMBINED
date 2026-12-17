import { Suspense } from "react";
import { AppShell } from "@/components/AppShell";
import UploadView from "./UploadView";

export default function Page() {
  return (
    <Suspense>
      <AppShell>
        <UploadView />
      </AppShell>
    </Suspense>
  );
}
