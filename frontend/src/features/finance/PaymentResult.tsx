import { Undo2, X } from "lucide-react";

import { Dot } from "@/components/ds/Dot";
import { Button } from "@/components/ui/button";
import type { MessageKey } from "@/i18n";

import type { ApplyResult } from "./financeApi";
import { resultText } from "./resultText";

type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;

/**
 * The result line under the Payments tab's header after a save: a status dot, the sentence, and Undo while the
 * payment is applied to something. It stays until the person hides it or records another payment.
 */
export function PaymentResultLine({ t, result, undo, undoing, error, hide }: {
  t: Translate;
  result: ApplyResult;
  undo: (() => void) | null;
  undoing: boolean;
  error: string | null;
  hide: () => void;
}) {
  const status = result.outcome === "applied" ? "success" : "neutral";
  return (
    <div role="status" aria-label={t("payments.result.label")} className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-line bg-surface px-4 py-3">
      <Dot status={status} />
      <p className="min-w-0 flex-1 text-sm font-medium text-t1">{resultText(t, result)}</p>
      {undo && (
        <Button type="button" variant="secondary" size="sm" className="gap-1.5" disabled={undoing} onClick={undo}>
          <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />{t("payments.undo")}
        </Button>
      )}
      <Button type="button" variant="ghost" size="icon" aria-label={t("payments.result.dismiss")} onClick={hide}>
        <X className="h-4 w-4" aria-hidden="true" />
      </Button>
      {error && <p role="alert" className="basis-full text-sm text-red-600">{error}</p>}
    </div>
  );
}
