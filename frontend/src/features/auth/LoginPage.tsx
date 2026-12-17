import { Eye, EyeOff } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/api";
import { safeNext } from "@/lib/safeNext";
import { useAppDispatch } from "@/app/hooks";

import { AuthCard } from "./AuthCard";
import { authErrorMessage } from "./authErrors";
import { useCsrfQuery, useLoginMutation, useVerifyTotpMutation, type NextStage } from "./authApi";

/**
 * Sign-in: email and password, then a code from the authenticator (or a recovery code). The server answers every
 * failure the same way. Before the first enrolment, or after a recovery code, it sends the user to enrol.
 */
export function LoginPage() {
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
  const trustDeviceHelpId = useId();
  const [login, loginState] = useLoginMutation();
  const [verify, verifyState] = useVerifyTotpMutation();
  const [error, setError] = useState<string | null>(null);

  function proceed(stage: NextStage) {
    if (stage === "mfa_pending") {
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
    const result = await verify(useRecovery ? { recovery_code: value } : { code: value, trust_device: form.has("trust_device") });
    if (!result.error) return proceed(result.data.next);
    if ((result.error as { status?: number }).status === 401) {
      setStep("password"); // the 5-minute sign-in window ended, or too many wrong codes
      setError("Your sign-in expired. Enter your password again.");
    } else {
      setError(authErrorMessage(result.error));
    }
  }

  if (step === "totp") {
    return (
      <AuthCard
        title="Two-step verification"
        description={useRecovery ? "Enter one of your recovery codes." : "Enter the 6-digit code from your authenticator app."}
      >
        {/* keys: React must never reuse the email input's DOM node (and its value) for the code field */}
        <form key={useRecovery ? "recovery" : "totp"} className="space-y-4" onSubmit={submitCode}>
          <Field colon={false} label={useRecovery ? "Recovery code" : "Authenticator code"}>
            <Input
              name="code"
              required
              autoFocus
              autoComplete="one-time-code"
              inputMode={useRecovery ? "text" : "numeric"}
              maxLength={useRecovery ? 16 : 6}
            />
          </Field>
          {!useRecovery && (
            <div className="space-y-1">
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" name="trust_device" className="accent-primary" aria-describedby={trustDeviceHelpId} />
                Keep me signed in on this device for 30 days
              </label>
              <p id={trustDeviceHelpId} className="text-xs text-muted-foreground">
                No password or code on this device until then. Risky actions still ask for your code every time. Do
                not tick this on a shared computer.
              </p>
            </div>
          )}
          <FormError message={error} />
          <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={verifyState.isLoading}>
            Verify
          </Button>
        </form>
        <Button type="button" variant="link" className="h-auto p-0 text-sm font-medium" onClick={() => setUseRecovery(!useRecovery)}>
          {useRecovery ? "Use the authenticator app instead" : "Lost your authenticator? Use a recovery code"}
        </Button>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Sign in" description="Sign in to your account to continue">
      <form key="password" className="space-y-4" onSubmit={submitPassword}>
        <Field colon={false} label="Email">
          <Input name="email" type="email" required autoFocus autoComplete="username" placeholder="Enter your email" />
        </Field>
        <div className="space-y-1.5">
          <Field colon={false} label="Password" htmlFor={passwordId}>
            <span className="relative block w-full">
              <Input id={passwordId} name="password" type={showPassword ? "text" : "password"} required autoComplete="current-password"
                placeholder="Enter your password" className="h-12 pr-10" />
              <Button type="button" variant="ghost" size="icon" aria-label={showPassword ? "Hide the password" : "Show the password"} aria-pressed={showPassword}
                className="absolute right-1 top-1/2 -translate-y-1/2 text-muted-foreground hover:bg-transparent hover:text-foreground"
                onClick={() => setShowPassword(!showPassword)}>
                {showPassword ? <EyeOff className="h-5 w-5" aria-hidden="true" /> : <Eye className="h-5 w-5" aria-hidden="true" />}
              </Button>
            </span>
          </Field>
        </div>
        <FormError message={error} />
        <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={loginState.isLoading}>
          Continue
        </Button>
      </form>
      <div className="flex justify-between text-sm">
        <Link to="/forgot-password" className="text-sm font-medium text-primary hover:underline">
          Forgot your password?
        </Link>
      </div>
      <p className="text-xs text-gray-500" data-testid="next-path">
        After sign-in you will return to <code>{next}</code>.
      </p>
    </AuthCard>
  );
}
