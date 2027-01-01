import { ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useT } from "@/i18n";
import { STEP_UP_AR } from "@/i18n/stepUpPurposes";
import type { ApiError } from "@/lib/api/errors";
import { setStepUpCanceller, setStepUpHandler } from "@/lib/api/stepUp";

import { AuthProblem } from "./AuthProblem";
import { useAuthError } from "./authErrors";
import { STEP_UP_LABELS, sentence, useStepUpMutation } from "./authApi";
import { CODE_LENGTH } from "./code";
import { CodeInput } from "./CodeInput";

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
  const { t, language } = useT();
  const labels = language === "ar" ? STEP_UP_AR : STEP_UP_LABELS;
  const authErrorMessage = useAuthError();
  const [pending, setPending] = useState<Pending | null>(null);
  const pendingRef = useRef<Pending | null>(null);
  const [stepUp, state] = useStepUpMutation();
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const codeField = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setStepUpHandler(
      (purpose) =>
        new Promise<boolean>((resolve) => {
          pendingRef.current?.resolve(false); // one dialog at a time: an older request gives up
          const next = { purpose, resolve };
          pendingRef.current = next;
          setError(null);
          setCode("");
          setPending(next);
        }),
    );
    setStepUpCanceller((purpose) => {
      if (pendingRef.current?.purpose !== purpose) return;
      pendingRef.current.resolve(false);
      pendingRef.current = null;
      setPending(null);
    });
    return () => { setStepUpHandler(null); setStepUpCanceller(null); };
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
    const result = await stepUp({ purpose: pending.purpose, code });
    if (pendingRef.current !== pending) return; // cancelled, or another question, while the code was checked
    if (!result.error) return close(true);
    const wrong = (result.error as Partial<ApiError>).code === "invalid_credentials";
    if (wrong) {
      setCode("");
      codeField.current?.focus();
    }
    setError(wrong ? `${t("auth.totp.wrongTitle")}. ${t("auth.totp.wrongHelp")}` : authErrorMessage(result.error));
  }

  return (
    <Dialog open={pending !== null} onOpenChange={(open) => (open ? undefined : close(false))}>
      <DialogContent>
        <DialogHeader><DialogTitle>{t("auth.stepUp.title")}</DialogTitle></DialogHeader>
        <DialogDescription asChild>
          <div className="flex flex-col gap-3.5">
            <p className="m-0">{t("auth.stepUp.enterCode")}</p>
            <p className="m-0 flex items-start gap-3 rounded-[10px] bg-warn-tint px-3.5 py-3 font-semibold text-t1">
              <ShieldCheck aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-4 shrink-0 text-warn" />
              <span className="min-w-0">{sentence((pending && labels[pending.purpose]) ?? t("auth.stepUp.defaultPurpose"))}</span>
            </p>
          </div>
        </DialogDescription>
        <form className="flex flex-col gap-[18px]" onSubmit={submit}>
          <CodeInput name="code" aria-label={t("auth.totp.codeLabel")} required autoFocus ref={codeField} value={code} onChange={setCode} />
          <AuthProblem message={error} />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => close(false)}>
              {t("common.cancel")}
            </Button>
            <Button type="submit" disabled={state.isLoading || code.length < CODE_LENGTH}>
              {t("common.confirm")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
