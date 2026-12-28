import { Eye, EyeOff } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import { safeNext } from "@/lib/safeNext";
import { useAppDispatch } from "@/app/hooks";

import { AuthCard } from "./AuthCard";
import { AuthProblem } from "./AuthProblem";
import { useAuthError } from "./authErrors";
import { useCsrfQuery, useLoginMutation, useVerifyTotpMutation, type NextStage } from "./authApi";
import { CODE_LENGTH } from "./code";
import { CodeInput } from "./CodeInput";

/**
 * Sign-in: email and password, then a code from the authenticator (or a recovery code). The server answers every
 * failure the same way. Before the first enrolment, or after a recovery code, it sends the user to enrol.
 */
export function LoginPage() {
  const { t } = useT();
  const authErrorMessage = useAuthError();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  // The one place the cache is emptied on sign-out: sign-out, an ended session (401) and a sign-out in another tab all
  // end here. By the time this page mounts, the protected pages have unmounted, so
  // nothing can fetch their data (client contacts included) again: empty the cache now. Anything still in flight is
  // dropped when it answers, as its cache entry no longer exists. Declared before useCsrfQuery, so it runs first.
  useEffect(() => {
    dispatch(api.util.resetApiState());
  }, [dispatch]);
  useCsrfQuery(); // sets the CSRF cookie before the first POST
  const [step, setStep] = useState<"password" | "totp">("password");
  const [useRecovery, setUseRecovery] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const passwordId = useId();
  const trustDeviceId = useId();
  const trustDeviceHelpId = useId();
  const [login, loginState] = useLoginMutation();
  const [verify, verifyState] = useVerifyTotpMutation();
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const codeField = useRef<HTMLInputElement>(null);
  const [wrongCode, setWrongCode] = useState(false);

  function proceed(stage: NextStage) {
    if (stage === "mfa_pending") {
      setCode("");
      setWrongCode(false);
      setStep("totp");
    } else if (stage === "enrolment") {
      navigate(`/enrol?next=${encodeURIComponent(next)}`, { replace: true });
    } else {
      dispatch(api.util.resetApiState());
      navigate(next, { replace: true });
    }
  }

  async function submitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    const result = await login({ email: String(form.get("email")), password: String(form.get("password")) });
    if (result.error) setError(authErrorMessage(result.error));
    else proceed(result.data.next);
  }

  async function submitCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = String(form.get("code")).trim();
    setError(null);
    setWrongCode(false);
    const result = await verify(useRecovery ? { recovery_code: value } : { code: value, trust_device: form.has("trust_device") });
    if (!result.error) return proceed(result.data.next);
    if ((result.error as { status?: number }).status === 401) {
      setStep("password"); // the 5-minute sign-in window ended, or too many wrong codes
      setError(t("auth.totp.expired"));
    } else if (!useRecovery && (result.error as Partial<ApiError>).code === "invalid_credentials") {
      setWrongCode(true); // the password was right already, so this says nothing new to a stranger
      setCode("");
      codeField.current?.focus();
      setError(t("auth.totp.wrongHelp"));
    } else {
      setError(authErrorMessage(result.error));
    }
  }

  if (step === "totp") {
    return (
      <AuthCard
        title={t(useRecovery ? "auth.totp.titleRecovery" : wrongCode ? "auth.totp.wrongTitle" : "auth.totp.title")}
        description={t(useRecovery ? "auth.totp.descriptionRecovery" : wrongCode ? "auth.totp.wrongDescription" : "auth.totp.descriptionCode")}
      >
        {/* keys: React must never reuse the email input's DOM node (and its value) for the code field */}
        <form key={useRecovery ? "recovery" : "totp"} className="flex flex-col gap-[18px]" onSubmit={submitCode}>
          {useRecovery ? (
            <Field label={t("auth.totp.recoveryLabel")}>
              <Input name="code" required autoFocus autoComplete="one-time-code" maxLength={16} dir="ltr" className="font-mono rtl:text-end" />
            </Field>
          ) : <CodeInput name="code" aria-label={t("auth.totp.codeLabel")} required autoFocus ref={codeField} value={code} onChange={setCode} className="rtl:self-end" />}
          {!useRecovery && (
            <div className="grid grid-cols-[16px_minmax(0,1fr)] gap-x-2.5">
              <Checkbox id={trustDeviceId} name="trust_device" aria-describedby={trustDeviceHelpId} className="mt-[3px]" />
              <label htmlFor={trustDeviceId} className="text-[13.5px] leading-[1.6] text-t1 ar:text-[14px]">{t("auth.totp.keepSignedIn")}</label>
              <p id={trustDeviceHelpId} className="col-start-2 m-0 text-[12px] leading-[1.65] text-t3 ar:text-[12.5px]">{t("auth.totp.keepSignedInHelp")}</p>
            </div>
          )}
          <AuthProblem message={error} />
          <Button type="submit" className="w-full" disabled={verifyState.isLoading || (!useRecovery && code.length < CODE_LENGTH)}>
            {t("auth.totp.verify")}
          </Button>
        </form>
        <Button type="button" variant="link" className="h-auto self-start p-0 text-[12.5px]" onClick={() => { setUseRecovery(!useRecovery); setError(null); setWrongCode(false); setCode(""); }}>
          {useRecovery ? t("auth.totp.useApp") : t("auth.totp.useRecovery")}
        </Button>
      </AuthCard>
    );
  }

  return (
    <AuthCard title={t("auth.signIn.title")} description={t("auth.signIn.description")}>
      <form key="password" className="flex flex-col gap-[18px]" onSubmit={submitPassword}>
        <Field label={t("auth.email")}>
          <Input name="email" type="email" required autoFocus autoComplete="username" dir="ltr" className="font-mono rtl:text-end" />
        </Field>
        <Field label={t("auth.password")} htmlFor={passwordId}>
            <span className="relative block w-full">
              <Input id={passwordId} name="password" type={showPassword ? "text" : "password"} required autoComplete="current-password" className="pe-9" />
              <Button type="button" variant="ghost" size="icon" aria-label={showPassword ? t("auth.hidePassword") : t("auth.showPassword")} aria-pressed={showPassword}
                className="absolute end-0.5 top-0.5 text-t3 hover:bg-transparent hover:text-t1"
                onClick={() => setShowPassword(!showPassword)}>
                {showPassword ? <EyeOff aria-hidden="true" strokeWidth={1.75} className="size-4" /> : <Eye aria-hidden="true" strokeWidth={1.75} className="size-4" />}
              </Button>
            </span>
        </Field>
        <AuthProblem message={error} />
        <Button type="submit" className="w-full" disabled={loginState.isLoading}>
          {t("common.continue")}
        </Button>
      </form>
      <Link to="/forgot-password" className="self-start text-[12.5px] font-medium text-primary-text hover:underline">{t("auth.forgot")}</Link>
    </AuthCard>
  );
}
