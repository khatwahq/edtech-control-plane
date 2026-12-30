import { useEffect, useRef, useState } from "react";
import { useDispatch } from "react-redux";

import { api } from "@/lib/api/api";

/** One request at a time, with its refusal shown under the form. */
export function useSend(): [(send: () => Promise<{ error?: unknown }>) => Promise<void>, unknown] {
  const [error, setError] = useState<unknown>(null);
  return [async (send) => { setError(null); const result = await send(); if (result.error) setError(result.error); }, error];
}

/** The step's own line, its done mark and the server's state follow the work at once: `now` names where the work stands (null: not read yet). */
export function useFollow(now: string | null) {
  const dispatch = useDispatch();
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (seen.current !== null && now !== null && seen.current !== now) dispatch(api.util.invalidateTags(["Onboarding", "Servers"]));
    if (now !== null) seen.current = now;
  }, [now, dispatch]);
}
