import { useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/api";
import { fieldErrors } from "@/lib/api/errorMessages";
import { takeLinkToken } from "@/lib/linkToken";
import { safeNext } from "@/lib/safeNext";

import { AuthCard } from "./AuthCard";
import { authErrorMessage } from "./authErrors";
import {
  useAcceptInvitationMutation,
  useConfirmEnrolmentMutation,
  useCsrfQuery,
  useRedeemEnrolmentLinkMutation,
  useStartEnrolmentMutation,
  type Enrolment,
} from "./authApi";
import { QrCode } from "./QrCode";
import { RecoveryCodes } from "./RecoveryCodes";

const LINK_ERROR =
  "This link is not valid, has been used or has expired, or the details don't match. Check which option applies to you, or ask for a new link.";

function EnrolmentLinkForm({ token, onSuccess }: { token: string; onSuccess: () => void }) {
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
      setError("The passwords don't match.");
      return;
    }
    const result = invited
      ? await accept({ token, email, new_password: password })
      : await redeem({ token, email, password });
    if (!result.error) return onSuccess();
    if (invited && "status" in result.error && result.error.status === 400 && result.error.code !== "invalid_link") {
      const messages = fieldErrors(result.error).new_password;
      if (messages?.length) return setPasswordError(messages.join(" "));
    }
    const { status, code } = result.error as { status?: number; code?: string };
    // Throttling, a network failure or an expired page say so; every other refusal is the one generic message,
    // so the form never tells whether an account exists.
    setError(status === 0 || code === "throttled" || code === "csrf_failed" ? authErrorMessage(result.error) ?? LINK_ERROR : LINK_ERROR);
  }

  return (
    <AuthCard title="Set up your authenticator" description="Confirm your account to use this single-use link.">
      <form className="space-y-4" onSubmit={submit}>
        <fieldset className="space-y-2 text-sm" disabled={busy}>
          <legend className="font-medium">Which applies to you?</legend>
          <label className="flex items-baseline gap-2">
            <input type="radio" name="mode" className="accent-primary" checked={invited} onChange={() => changeMode(true)} />
            I was invited and need to choose a password
          </label>
          <label className="flex items-baseline gap-2">
            <input type="radio" name="mode" className="accent-primary" checked={!invited} onChange={() => changeMode(false)} />
            I already have a password (my authenticator was reset)
          </label>
        </fieldset>
        <Field colon={false} label="Email">
          <Input name="email" type="email" required autoComplete="username" />
        </Field>
        {invited ? (
          <>
            <div className="space-y-1.5">
              <Field colon={false} label="New password">
                <Input
                  name="new_password"
                  type="password"
                  required
                  autoComplete="new-password"
                  aria-invalid={Boolean(passwordError)}
                  aria-describedby={passwordError ? "password-hint password-error" : "password-hint"}
                />
              </Field>
              <p id="password-hint" className="text-xs text-gray-500">
                At least 12 characters, not a common password, and not too similar to your email.
              </p>
              {passwordError && <div id="password-error"><FormError message={passwordError} /></div>}
            </div>
            <Field colon={false} label="Confirm new password">
              <Input name="confirmation" type="password" required autoComplete="new-password" />
            </Field>
          </>
        ) : (
          <Field colon={false} label="Password">
            <Input name="password" type="password" required autoComplete="current-password" />
          </Field>
        )}
        <FormError message={error} />
        <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={busy}>Continue</Button>
      </form>
    </AuthCard>
  );
}

/**
 * TOTP enrolment at first sign-in, after a recovery code, or through an invitation or authenticator reset link.
 * Shows the QR and the key once, then the recovery codes once.
 */
export function EnrolPage() {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  useCsrfQuery();
  const [linkToken] = useState(takeLinkToken);
  const [stage, setStage] = useState<"link" | "start" | "scan" | "codes">(linkToken ? "link" : "start");
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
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
      setError(authErrorMessage(result.error));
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
      <AuthCard title="Your recovery codes">
        <RecoveryCodes codes={codes} onDone={finish} />
      </AuthCard>
    );
  }

  if (stage === "scan" && enrolment) {
    const key = new URL(enrolment.otpauth_uri).searchParams.get("secret") ?? "";
    return (
      <AuthCard title="Scan the code" description="Add the account to your authenticator app, then enter the code it shows.">
        <QrCode rows={enrolment.qr} label="QR code for your authenticator app" />
        <details className="text-sm text-gray-500">
          <summary className="cursor-pointer">Can't scan? Enter the key by hand</summary>
          <code className="mt-2 block break-all rounded-md bg-gray-50 p-2 font-mono text-xs text-gray-900">{key}</code>
        </details>
        <form key="code" className="space-y-4" onSubmit={submitCode}>
          <Field colon={false} label="Authenticator code">
            <Input name="code" required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
          </Field>
          <FormError message={error} />
          <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={confirmState.isLoading}>
            Confirm
          </Button>
        </form>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Set up two-step verification"
      description="Every account needs an authenticator app (TOTP) before it can do anything else."
    >
      <FormError message={error} />
      <Button type="button" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" onClick={() => void begin()} disabled={startState.isLoading}>
        Show my QR code
      </Button>
    </AuthCard>
  );
}
