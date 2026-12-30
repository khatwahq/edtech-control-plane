import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { takeLinkToken } from "@/lib/linkToken";

import { AuthCard } from "./AuthCard";
import { AuthProblem } from "./AuthProblem";
import { useAuthError } from "./authErrors";
import { useConfirmPasswordResetMutation, useCsrfQuery } from "./authApi";
import { CodeInput } from "./CodeInput";
import { passwordProblem } from "./passwordProblem";

/** Sets a new password from a single-use link. Every session of the account is signed out afterwards. */
export function ResetPasswordPage() {
  const { language, t } = useT();
  const authErrorMessage = useAuthError();
  useCsrfQuery();
  const [token] = useState(takeLinkToken);
  const [confirm, state] = useConfirmPasswordResetMutation();
  const [code, setCode] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password"));
    setError(null);
    if (password !== String(form.get("again"))) {
      setError(t("auth.reset.differ"));
      return;
    }
    const result = await confirm({ token: token ?? "", new_password: password, code: String(form.get("code")).trim() });
    if (!result.error) return setDone(true);
    const fields = (result.error as Partial<ApiError>).fields;
    setError((fields?.new_password && passwordProblem(fields.new_password, t, language)) ?? authErrorMessage(result.error));
  }

  if (!token) {
    return (
      <AuthCard title={t("auth.forgotPage.title")} description={t("auth.reset.needLink")}>
        <Link to="/forgot-password" className="self-start text-[12.5px] font-medium text-primary-text hover:underline">
          {t("auth.reset.askNew")}
        </Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard title={t("auth.reset.title")}>
      {done ? (
        <>
          <p role="status" className="m-0 text-[13.5px] leading-[1.65] text-t1 ar:text-[14px]">
            {t("auth.reset.done")}
          </p>
          <Link to="/login" className="self-start text-[12.5px] font-medium text-primary-text hover:underline">
            {t("auth.reset.signIn")}
          </Link>
        </>
      ) : (
        <form className="flex flex-col gap-[18px]" onSubmit={submit}>
          <Field label={t("auth.reset.newPassword")} hint={t("auth.reset.passwordHint")}>
            <Input name="password" type="password" required minLength={12} autoComplete="new-password" />
          </Field>
          <Field label={t("auth.reset.again")}>
            <Input name="again" type="password" required autoComplete="new-password" />
          </Field>
          <Field label={t("auth.totp.codeLabel")} hint={t("auth.reset.codeHint")}>
            <CodeInput name="code" value={code} onChange={setCode} />
          </Field>
          <AuthProblem message={error} />
          <Button type="submit" className="w-full" disabled={state.isLoading}>
            {t("auth.reset.set")}
          </Button>
        </form>
      )}
    </AuthCard>
  );
}
