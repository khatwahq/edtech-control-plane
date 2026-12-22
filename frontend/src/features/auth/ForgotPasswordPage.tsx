import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";

import { AuthCard } from "./AuthCard";
import { useAuthError } from "./authErrors";
import { useCsrfQuery, useRequestPasswordResetMutation } from "./authApi";

/** Asks for a reset link. The answer is the same whether or not the account exists. */
export function ForgotPasswordPage() {
  const { t } = useT();
  const authErrorMessage = useAuthError();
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
      title={t("auth.forgotPage.title")}
      description={t("auth.forgotPage.description")}
    >
      {sent ? (
        <p role="status" className="text-sm text-gray-900">
          {t("auth.forgotPage.sent")}
        </p>
      ) : (
        <form className="space-y-4" onSubmit={submit}>
          <Field colon={false} label={t("auth.email")}>
            <Input name="email" type="email" required autoFocus autoComplete="username" />
          </Field>
          <FormError message={error} />
          <Button type="submit" className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={state.isLoading}>
            {t("auth.forgotPage.send")}
          </Button>
        </form>
      )}
      <Link to="/login" className="text-sm font-medium text-primary-text hover:underline">
        {t("auth.forgotPage.back")}
      </Link>
    </AuthCard>
  );
}
