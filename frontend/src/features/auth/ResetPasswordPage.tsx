import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { ApiError } from "@/lib/api/errors";
import { takeLinkToken } from "@/lib/linkToken";

import { AuthCard } from "./AuthCard";
import { authErrorMessage } from "./authErrors";
import { useConfirmPasswordResetMutation, useCsrfQuery } from "./authApi";

/** Sets a new password from a single-use link. Every session of the account is signed out afterwards. */
export function ResetPasswordPage() {
  useCsrfQuery();
  const [token] = useState(takeLinkToken);
  const [confirm, state] = useConfirmPasswordResetMutation();
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password"));
    setError(null);
    if (password !== String(form.get("again"))) {
      setError("The passwords differ.");
      return;
    }
    const result = await confirm({ token: token ?? "", new_password: password, code: String(form.get("code")).trim() });
    if (!result.error) return setDone(true);
    const fields = (result.error as Partial<ApiError>).fields;
    setError(fields?.new_password?.join(" ") ?? authErrorMessage(result.error));
  }

  if (!token) {
    return (
      <AuthCard title="Reset your password" description="This page needs the link from your email.">
        <Link to="/forgot-password" className="text-sm font-medium text-primary hover:underline">
          Ask for a new link
        </Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Choose a new password">
      {done ? (
        <>
          <p role="status" className="text-sm text-gray-900">
            Your password was changed and every session was signed out.
          </p>
          <Link to="/login" className="text-sm font-medium text-primary hover:underline">
            Sign in
          </Link>
        </>
      ) : (
        <form className="space-y-4" onSubmit={submit}>
          <Field colon={false} label="New password" hint="At least 12 characters, not a common password.">
            <Input name="password" type="password" required minLength={12} autoComplete="new-password" />
          </Field>
          <Field colon={false} label="New password again">
            <Input name="again" type="password" required autoComplete="new-password" />
          </Field>
          <Field colon={false} label="Authenticator code" hint="Leave empty only for a link printed on the host by an Owner.">
            <Input name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
          </Field>
          <FormError message={error} />
          <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={state.isLoading}>
            Set the password
          </Button>
        </form>
      )}
    </AuthCard>
  );
}
