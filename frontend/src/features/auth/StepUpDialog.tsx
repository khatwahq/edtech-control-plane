import { useEffect, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/api";
import { setStepUpHandler } from "@/lib/api/stepUp";
import { formatClock } from "@/lib/datetime";

import { authErrorMessage } from "./authErrors";
import { STEP_UP_LABELS, sentence, useStepUpMutation } from "./authApi";

interface Pending {
  purpose: string;
  requestedAt: number;
  resolve: (ok: boolean) => void;
}

/**
 * Mounted once (App). On `403 step_up_required` the base query calls the handler registered here: the dialog asks
 * for a fresh authenticator code for that purpose; the server keeps the proof (one purpose, single use, 5 minutes)
 * and the base query retries the request once.
 */
export function StepUpDialog() {
  const [pending, setPending] = useState<Pending | null>(null);
  const pendingRef = useRef<Pending | null>(null);
  const [stepUp, state] = useStepUpMutation();
  const [error, setError] = useState<string | null>(null);
  const { data: me } = api.endpoints.getMe.useQueryState(undefined);
  const policy = me?.step_up;
  let guidance = "";
  if (pending && policy) {
    if (policy.always_ask.includes(pending.purpose)) {
      guidance = "This action always asks for a code.";
    } else if (policy.grace_seconds > 0) {
      guidance = `No code needed again until ${formatClock(new Date(pending.requestedAt + policy.grace_seconds * 1000).toISOString())}.`;
    }
  }

  useEffect(() => {
    setStepUpHandler(
      (purpose) =>
        new Promise<boolean>((resolve) => {
          pendingRef.current?.resolve(false); // one dialog at a time: an older request gives up
          const next = { purpose, requestedAt: Date.now(), resolve };
          pendingRef.current = next;
          setError(null);
          setPending(next);
        }),
    );
    return () => setStepUpHandler(null);
  }, []);

  function close(ok: boolean) {
    pendingRef.current?.resolve(ok);
    pendingRef.current = null;
    setPending(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pending) return;
    setError(null);
    const code = String(new FormData(event.currentTarget).get("code")).trim();
    const result = await stepUp({ purpose: pending.purpose, code });
    if (result.error) setError(authErrorMessage(result.error));
    else close(true);
  }

  return (
    <Dialog open={pending !== null} onOpenChange={(open) => (open ? undefined : close(false))}>
      <DialogContent>
        <DialogTitle>Confirm it is you</DialogTitle>
        <DialogDescription>
          {sentence((pending && STEP_UP_LABELS[pending.purpose]) ?? "This action needs a fresh code.")} Enter the code
          from your authenticator app.{guidance && ` ${guidance}`}
        </DialogDescription>
        <form className="mt-4 space-y-4" onSubmit={submit}>
          <Field label="Authenticator code">
            <Input name="code" required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
          </Field>
          <FormError message={error} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={state.isLoading}>
              Confirm
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
