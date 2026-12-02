import { useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/input";
import { api } from "@/lib/api/api";
import { takeLinkToken } from "@/lib/linkToken";
import { safeNext } from "@/lib/safeNext";

import { AuthCard } from "./AuthCard";
import { authErrorMessage } from "./authErrors";
import {
  useConfirmEnrolmentMutation,
  useCsrfQuery,
  useRedeemEnrolmentLinkMutation,
  useStartEnrolmentMutation,
  type Enrolment,
} from "./authApi";
import { QrCode } from "./QrCode";
import { RecoveryCodes } from "./RecoveryCodes";

/**
 * TOTP enrolment: mandatory at first sign-in, after a recovery code, and from a single-use enrolment link (which
 * also needs the account's email and password). Shows the QR and the key once, then the recovery codes once.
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
  const [redeem, redeemState] = useRedeemEnrolmentLinkMutation();
  const [start, startState] = useStartEnrolmentMutation();
  const [confirm, confirmState] = useConfirmEnrolmentMutation();

  function signInAgain() {
    navigate(`/login?next=${encodeURIComponent(next)}`, { replace: true });
  }

  async function submitLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    const result = await redeem({
      token: linkToken ?? "",
      email: String(form.get("email")),
      password: String(form.get("password")),
    });
    if (result.error) setError(authErrorMessage(result.error));
    else setStage("start");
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

  if (stage === "link") {
    return (
      <AuthCard title="Set up your authenticator" description="Confirm your account to use this single-use link.">
        <form key="link" className="space-y-4" onSubmit={submitLink}>
          <Field label="Email">
            <Input name="email" type="email" required autoComplete="username" />
          </Field>
          <Field label="Password">
            <Input name="password" type="password" required autoComplete="current-password" />
          </Field>
          <FormError message={error} />
          <Button type="submit" className="w-full" disabled={redeemState.isLoading}>
            Continue
          </Button>
        </form>
      </AuthCard>
    );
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
        <details className="text-label text-ink-muted">
          <summary className="cursor-pointer">Can't scan? Enter the key by hand</summary>
          <code className="mt-2 block break-all rounded-control bg-surface-soft p-2 font-mono text-caption text-ink">{key}</code>
        </details>
        <form key="code" className="space-y-4" onSubmit={submitCode}>
          <Field label="Authenticator code">
            <Input name="code" required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
          </Field>
          <FormError message={error} />
          <Button type="submit" className="w-full" disabled={confirmState.isLoading}>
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
      <Button className="w-full" onClick={() => void begin()} disabled={startState.isLoading}>
        Show my QR code
      </Button>
    </AuthCard>
  );
}
