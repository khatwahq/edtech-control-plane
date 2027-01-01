import { useEffect, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";
import { setStepUpHandler } from "@/lib/api/stepUp";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useAuthError } from "./authErrors";
import { STEP_UP_LABELS, sentence, useStepUpMutation } from "./authApi";

interface Pending {
  purpose: string;
  resolve: (ok: boolean) => void;
}

/**
 * Mounted once (App). On `403 step_up_required` the base query calls the handler registered here: the dialog asks
 * for a fresh authenticator code for that purpose; the server keeps the proof (one purpose, single use, 5 minutes)
 * and the base query retries the request once.
 */
export function StepUpDialog() {
  const { t } = useT();
  const tx = useBoardText();
  const authErrorMessage = useAuthError();
  const [pending, setPending] = useState<Pending | null>(null);
  const pendingRef = useRef<Pending | null>(null);
  const [stepUp, state] = useStepUpMutation();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setStepUpHandler(
      (purpose, wanted) =>
        new Promise<boolean>((resolve) => {
          pendingRef.current?.resolve(false); // one dialog at a time: an older request gives up
          const next = { purpose, resolve };
          pendingRef.current = next;
          setError(null);
          setPending(next);
          wanted?.addEventListener("abort", () => { // the form that asked is gone
            if (pendingRef.current !== next) return;
            pendingRef.current = null;
            setPending(null);
            resolve(false);
          });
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
    if (pendingRef.current !== pending) return; // given up meanwhile: this code is not for what is asked now
    if (result.error) setError(authErrorMessage(result.error));
    else close(true);
  }

  const label = pending && STEP_UP_LABELS[pending.purpose];
  return (
    <Dialog open={pending !== null} onOpenChange={(open) => (open ? undefined : close(false))}>
      <DialogContent>
        <DialogHeader><DialogTitle>{t("auth.stepUp.title")}</DialogTitle></DialogHeader>
        <DialogDescription>
          {sentence(label ? tx(label) : t("auth.stepUp.defaultPurpose"))} {t("auth.stepUp.enterCode")}
        </DialogDescription>
        <form className="grid gap-4" onSubmit={submit}>
          <Field label={t("auth.totp.codeLabel")}>
            <Input name="code" required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
          </Field>
          <FormError message={error} />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => close(false)}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" disabled={state.isLoading}>
              {t("common.confirm")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
