import { ServerCrash } from "lucide-react";

import { describeApiError } from "@/lib/api/errorMessages";

import { Button } from "./button";
import { EmptyState } from "./empty-state";

/** A failed read: the shared error text and a "Try again" button (never the raw error). */
export function QueryError({ title, error, retry }: { title: string; error: unknown; retry: () => void }) {
  return <EmptyState error icon={ServerCrash} title={title} description={describeApiError(error)} action={<Button variant="outline" onClick={() => void retry()}>Try again</Button>} />;
}
