"use client";

import { useEffect, useState, useSyncExternalStore } from "react";

/** Load data once on mount: { data, error, loading }. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({
    data: null, error: null, loading: true,
  });
  useEffect(() => {
    let live = true;
    fn().then(
      (data) => live && setState({ data, error: null, loading: false }),
      (e) => live && setState({ data: null, error: e instanceof Error ? e.message : String(e), loading: false }),
    );
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

/** "Good morning" etc. The server renders "Hello"; the browser fills in the time of day. */
function greetingNow() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
const noSubscribe = () => () => {};
export function useGreeting() {
  return useSyncExternalStore(noSubscribe, greetingNow, () => "Hello");
}
