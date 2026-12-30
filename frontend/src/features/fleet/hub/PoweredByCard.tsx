import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetPoweredByQuery, useSetPoweredByMutation } from "@/features/packages/signerApi";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { Card, NotAvailable } from "./parts";

function staleVersion(error: unknown): number | undefined {
  const apiError = error as Partial<ApiError> | undefined;
  return apiError?.code === "stale_version" && typeof apiError.version === "number" ? apiError.version : undefined;
}

/** The reason dialog: the switch changes only after a written reason and a fresh authenticator code (the base query asks for it). */
function ReasonDialog({ clientId, shown, version, onClose }: { clientId: string; shown: boolean; version: number; onClose: () => void }) {
  const tx = useBoardText();
  const [reason, setReason] = useState("");
  const [seen, setSeen] = useState(version);
  const [error, setError] = useState<unknown>(null);
  const [save, saving] = useSetPoweredByMutation();
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading || !reason.trim()) return;
    setError(null);
    const result = await save({ clientId, shown, reason: reason.trim(), version: seen });
    if (result.error) {
      setError(result.error);
      const latest = staleVersion(result.error);
      if (latest !== undefined) setSeen(latest);
      return;
    }
    toast.success(tx("Saved. It applies with the next signed file."));
    onClose();
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader><DialogTitle>{shown ? tx("Show Powered by Khatwa") : tx("Hide Powered by Khatwa")}</DialogTitle></DialogHeader>
        <DialogDescription>{tx("Asks for a fresh code from your authenticator app and is recorded in the audit log. It applies with the next signed file.")}</DialogDescription>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label={tx("Reason")}>
            <Textarea required aria-required="true" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
          <FormError message={fields.reason?.join(" ")} />
          <FormError message={error && !fields.reason ? describeApiError(error) : null} />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>{tx("Cancel")}</Button>
            <Button type="submit" disabled={saving.isLoading || !reason.trim()}>{tx("Confirm")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/**
 * The client's "Powered by Khatwa" signature switch (features.sign only: nobody else sees the card). A change needs a
 * reason and a step-up, and reaches the platform with the NEXT signed features file, never at once.
 */
export function PoweredByCard({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const me = useMe();
  const canSign = hasPermission(me, "features.sign");
  const state = useGetPoweredByQuery(client.id, { skip: !canSign });
  const [asking, setAsking] = useState<boolean | null>(null);
  if (!canSign) return null;
  const data = state.currentData;
  return (
    <Card title={tx("Powered by Khatwa")}>
      {state.isError ? <QueryError compact title={tx("Could not load")} error={state.error} retry={state.refetch} />
        : !data ? <NotAvailable>…</NotAvailable> : (
          <div className="flex items-center gap-3">
            <Switch checked={data.powered_by_khatwa} disabled={client.status === "archived"} aria-label={tx("Show Powered by Khatwa on this client's platform")}
              onCheckedChange={(next) => setAsking(next)} />
            <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{tx("Show Powered by Khatwa on this client's platform")}</span>
          </div>
        )}
      <p className="m-0 text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{tx("Applies with the next signed file. It changes nothing on the server until then.")}</p>
      {asking !== null && data && <ReasonDialog clientId={client.id} shown={asking} version={data.version} onClose={() => setAsking(null)} />}
    </Card>
  );
}
