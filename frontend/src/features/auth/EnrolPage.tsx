import { useRef, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { takeLinkToken } from "@/lib/linkToken";
import { safeNext } from "@/lib/safeNext";

import { AuthCard } from "./AuthCard";
import { passwordProblem } from "./passwordProblem";
import { AuthProblem } from "./AuthProblem";
import { useAuthError } from "./authErrors";
import {
  useAcceptInvitationMutation,
  useConfirmEnrolmentMutation,
  useCsrfQuery,
  useRedeemEnrolmentLinkMutation,
  useStartEnrolmentMutation,
  type Enrolment,
} from "./authApi";
import { CODE_LENGTH } from "./code";
import { CodeInput } from "./CodeInput";
import { QrCode } from "./QrCode";
import { RecoveryCodes } from "./RecoveryCodes";

function EnrolmentLinkForm({ token, onSuccess }: { token: string; onSuccess: () => void }) {
  const { language, t } = useT();
  const authErrorMessage = useAuthError();
  const linkError = t("auth.enrol.linkError");
  const [invited, setInvited] = useState(true);
  const [error, setError] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [accept, acceptState] = useAcceptInvitationMutation();
  const [redeem, redeemState] = useRedeemEnrolmentLinkMutation();
  const busy = acceptState.isLoading || redeemState.isLoading;

  function changeMode(invitation: boolean) {
    setInvited(invitation);
    setError("");
    setPasswordError("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email"));
    const password = String(form.get(invited ? "new_password" : "password"));
    setError("");
    setPasswordError("");
    if (invited && password !== form.get("confirmation")) {
      setError(t("auth.enrol.mismatch"));
      return;
    }
    const result = invited
      ? await accept({ token, email, new_password: password })
      : await redeem({ token, email, password });
    if (!result.error) return onSuccess();
    if (invited && "status" in result.error && result.error.status === 400 && result.error.code !== "invalid_link") {
      const messages = fieldErrors(result.error).new_password;
      if (messages?.length) return setPasswordError(passwordProblem(messages, t, language));
    }
    const { status, code } = result.error as { status?: number; code?: string };
    // Throttling, a network failure or an expired page say so; every other refusal is the one generic message,
    // so the form never tells whether an account exists.
    setError(status === 0 || code === "throttled" || code === "csrf_failed" ? authErrorMessage(result.error) ?? linkError : linkError);
  }

  return (
    <AuthCard title={t("auth.enrol.linkTitle")} description={t("auth.enrol.linkDescription")}>
      <form className="flex flex-col gap-[18px]" onSubmit={submit}>
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0 text-[13.5px] leading-[1.6] text-t1 ar:text-[14px]" disabled={busy}>
          <legend className="mb-1.5 p-0 text-[12.5px] font-medium text-t2">{t("auth.enrol.which")}</legend>
          <label className="flex items-baseline gap-2">
            <input type="radio" name="mode" className="accent-primary" checked={invited} onChange={() => changeMode(true)} />
            {t("auth.enrol.invited")}
          </label>
          <label className="flex items-baseline gap-2">
            <input type="radio" name="mode" className="accent-primary" checked={!invited} onChange={() => changeMode(false)} />
            {t("auth.enrol.existing")}
          </label>
        </fieldset>
        <Field label={t("auth.email")}>
          <Input name="email" type="email" required autoComplete="username" dir="ltr" className="font-mono rtl:text-end" />
        </Field>
        {invited ? (
          <>
            <div className="flex flex-col gap-1.5">
              <Field label={t("auth.reset.newPassword")}>
                <Input
                  name="new_password"
                  type="password"
                  required
                  autoComplete="new-password"
                  aria-invalid={Boolean(passwordError)}
                  aria-describedby={passwordError ? "password-hint password-error" : "password-hint"}
                />
              </Field>
              <p id="password-hint" className="m-0 text-[12px] leading-normal text-t3">
                {t("auth.enrol.passwordHint")}
              </p>
              {passwordError && <div id="password-error"><FormError message={passwordError} /></div>}
            </div>
            <Field label={t("auth.enrol.confirmPassword")}>
              <Input name="confirmation" type="password" required autoComplete="new-password" />
            </Field>
          </>
        ) : (
          <Field label={t("auth.password")}>
            <Input name="password" type="password" required autoComplete="current-password" />
          </Field>
        )}
        <AuthProblem message={error} />
        <Button type="submit" className="w-full" disabled={busy}>{t("common.continue")}</Button>
      </form>
    </AuthCard>
  );
}

/**
 * TOTP enrolment at first sign-in, after a recovery code, or through an invitation or authenticator reset link.
 * Shows the QR and the key once, then the recovery codes once.
 */
export function EnrolPage() {
  const { t } = useT();
  const authErrorMessage = useAuthError();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  useCsrfQuery();
  const [linkToken] = useState(takeLinkToken);
  const [stage, setStage] = useState<"link" | "start" | "scan" | "codes">(linkToken ? "link" : "start");
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [code, setCode] = useState("");
  const codeField = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [start, startState] = useStartEnrolmentMutation();
  const [confirm, confirmState] = useConfirmEnrolmentMutation();

  function signInAgain() {
    navigate(`/login?next=${encodeURIComponent(next)}`, { replace: true });
  }

  async function begin() {
    setError(null);
    const result = await start();
    if (result.error) {
      if ((result.error as { status?: number }).status === 401) return signInAgain();
      setError(authErrorMessage(result.error));
      return;
    }
    setEnrolment(result.data);
    setStage("scan");
  }

  async function submitCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const result = await confirm({ code: String(new FormData(event.currentTarget).get("code")).trim() });
    if (result.error) {
      if ((result.error as { status?: number }).status === 401) return signInAgain();
      const wrong = (result.error as Partial<ApiError>).code === "invalid_credentials";
      if (wrong) {
        setCode("");
        codeField.current?.focus();
      }
      setError(wrong ? `${t("auth.totp.wrongTitle")}. ${t("auth.totp.wrongHelp")}` : authErrorMessage(result.error));
      return;
    }
    setEnrolment(null); // the seed is gone from memory once confirmed
    setCodes(result.data.recovery_codes);
    setStage("codes");
  }

  function finish() {
    setCodes([]);
    dispatch(api.util.resetApiState());
    navigate(next, { replace: true });
  }

  if (stage === "link" && linkToken) {
    return <EnrolmentLinkForm token={linkToken} onSuccess={() => setStage("start")} />;
  }

  if (stage === "codes") {
    return (
      <AuthCard title={t("auth.enrol.codesTitle")}>
        <RecoveryCodes codes={codes} onDone={finish} />
      </AuthCard>
    );
  }

  if (stage === "scan" && enrolment) {
    const key = new URL(enrolment.otpauth_uri).searchParams.get("secret") ?? "";
    return (
      <AuthCard title={t("auth.enrol.scanTitle")} description={t("auth.enrol.scanDescription")}>
        <QrCode rows={enrolment.qr} label={t("auth.enrol.qrLabel")} />
        <details className="text-[12.5px] text-t2">
          <summary className="cursor-pointer">{t("auth.enrol.cantScan")}</summary>
          <code dir="ltr" className="mt-2 block break-all rounded-md bg-soft p-2 font-mono text-[12px] text-t1">{key}</code>
        </details>
        <form key="code" className="flex flex-col gap-[18px]" onSubmit={submitCode}>
          <Field label={t("auth.totp.codeLabel")}>
            <CodeInput name="code" required autoFocus ref={codeField} value={code} onChange={setCode} />
          </Field>
          <AuthProblem message={error} />
          <Button type="submit" className="w-full" disabled={confirmState.isLoading || code.length < CODE_LENGTH}>
            {t("common.confirm")}
          </Button>
        </form>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title={t("auth.enrol.startTitle")}
      description={t("auth.enrol.startDescription")}
    >
      <AuthProblem message={error} />
      <Button type="button" className="w-full" onClick={() => void begin()} disabled={startState.isLoading}>
        {t("auth.enrol.showQr")}
      </Button>
    </AuthCard>
  );
}
