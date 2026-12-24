import { ServerCrash } from "lucide-react";

import { describeApiError } from "@/lib/api/errorMessages";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Button } from "./button";
import { EmptyState } from "./empty-state";

/** A failed read: the shared error text and a "Try again" button (never the raw error). */
export function QueryError({ title, error, retry, compact }: { title: string; error: unknown; retry: () => void; compact?: boolean }) {
  const tx = useBoardText();
  if (compact) {
    // one small cell (a KPI card): the title, the reason and a text-only retry, never the big empty state
    return (
      <span role="alert" className="flex flex-col items-start gap-0.5 text-[12.5px] text-bad">
        <span>{title}</span>
        <span className="text-t3">{tx(describeApiError(error))}</span>
        <Button variant="ghost" size="compact" className="-ms-2" onClick={() => void retry()}>{tx("Try again")}</Button>
      </span>
    );
  }
  return <EmptyState error icon={ServerCrash} title={title} description={tx(describeApiError(error))} action={<Button variant="outline" onClick={() => void retry()}>{tx("Try again")}</Button>} />;
}
