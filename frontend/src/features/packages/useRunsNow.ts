import { useCallback, useEffect, useState } from "react";

import { hasNoServer } from "./deliveryRules";
import { comingOf, type Running, runningOf } from "./runningModules";
import { useGetDeliveriesQuery, useGetFeatureFilesQuery } from "./signerApi";

export interface RunsNow { checking: boolean; running: Running; coming: string[]; /** The client is known to have no server in service. */ noServer: boolean; recheck: () => void }

/**
 * What runs on the client's servers, read again when the window opens and whenever `recheck` is called (a refused try:
 * somebody else changed the client meanwhile). While `checking`, nothing is confirmed on what was read before.
 */
export function useRunsNow(clientId: string): RunsNow {
  const deliveries = useGetDeliveriesQuery(clientId);
  const files = useGetFeatureFilesQuery(clientId);
  const { refetch: readDeliveries } = deliveries;
  const { refetch: readFiles } = files;
  const [asked, setAsked] = useState(0);
  const [done, setDone] = useState(-1);
  useEffect(() => {
    let gone = false;
    void Promise.allSettled([readDeliveries(), readFiles()]).then(() => { if (!gone) setDone(asked); });
    return () => { gone = true; };
  }, [asked, readDeliveries, readFiles]);
  const recheck = useCallback(() => setAsked((n) => n + 1), []);
  // a reading that failed is not known, never what was read before it
  const read = !deliveries.isError && !files.isError;
  const list = read ? files.currentData?.results : undefined;
  return { checking: done !== asked, running: runningOf(read ? deliveries.currentData : undefined, list), coming: comingOf(deliveries.currentData, list), noServer: read && hasNoServer(deliveries.currentData), recheck };
}
