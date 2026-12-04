import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";

import { AuthCard } from "./AuthCard";
import { authErrorMessage } from "./authErrors";
import { useCsrfQuery, useRequestPasswordResetMutation } from "./authApi";

/** Asks for a reset link. The answer is the same whether or not the account exists. */
export function ForgotPasswordPage() {
  useCsrfQuery();
  const [request, state] = useRequestPasswordResetMutation();
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const result = await request({ email: String(new FormData(event.currentTarget).get("email")) });
    if (result.error) setError(authErrorMessage(result.error));
    else setSent(true);
  }

  return (
    <AuthCard
      title="Reset your password"
      description="You will need your authenticator app too. Lost both? An Owner must verify you in person or by video."
    >
      {sent ? (
        <p role="status" className="text-sm text-gray-900">
          If the account exists and has an authenticator, a link valid for 30 minutes is on its way.
        </p>
      ) : (
        <form className="space-y-4" onSubmit={submit}>
          <Field colon={false} label="Email">
            <Input name="email" type="email" required autoFocus autoComplete="username" />
          </Field>
          <FormError message={error} />
          <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={state.isLoading}>
            Send the link
          </Button>
        </form>
      )}
      <Link to="/login" className="text-sm font-medium text-primary hover:underline">
        Back to sign-in
      </Link>
    </AuthCard>
  );
}
