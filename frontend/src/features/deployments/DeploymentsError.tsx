import { RotateCw, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useBoardText } from "@/pages/designV2/useBoardText";

/** The releases, the servers or the history could not be read (Screen 45): nothing changed, and deploying waits. */
export function DeploymentsError({ onRetry }: { onRetry: () => void }) {
  const tx = useBoardText();
  return (
    <div role="alert" className="flex flex-wrap items-start gap-3.5 rounded-lg bg-bad-tint p-4">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center text-bad"><TriangleAlert strokeWidth={1.75} className="size-4" /></span>
      <div className="flex min-w-[200px] flex-1 flex-col gap-[5px]">
        <span className="text-[14.5px] font-semibold text-bad">{tx("We could not load releases and history")}</span>
        <span className="text-[12.5px] leading-[1.65] text-t2">{tx("Nothing was changed on any server. Deploy is paused until this loads.")}</span>
        <span className="text-[12px] text-t3">{tx("Trying again by itself in 10 seconds…")}</span>
      </div>
      <Button size="compact" onClick={onRetry}><RotateCw aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Try again · section")}</Button>
    </div>
  );
}
