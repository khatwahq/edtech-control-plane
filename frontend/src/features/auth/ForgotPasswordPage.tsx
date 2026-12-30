import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";

import { AuthCard } from "./AuthCard";
import { AuthProblem } from "./AuthProblem";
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
        <p role="status" className="m-0 text-[13.5px] leading-[1.65] text-t1 ar:text-[14px]">
          {t("auth.forgotPage.sent")}
        </p>
      ) : (
        <form className="flex flex-col gap-[18px]" onSubmit={submit}>
          <Field label={t("auth.email")}>
            <Input name="email" type="email" required autoFocus autoComplete="username" dir="ltr" className="font-mono rtl:text-end" />
          </Field>
          <AuthProblem message={error} />
          <Button type="submit" className="w-full" disabled={state.isLoading}>
            {t("auth.forgotPage.send")}
          </Button>
        </form>
      )}
      <Link to="/login" className="self-start text-[12.5px] font-medium text-primary-text hover:underline">
        {t("auth.forgotPage.back")}
      </Link>
    </AuthCard>
  );
}
