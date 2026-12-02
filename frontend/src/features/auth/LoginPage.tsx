import { useSearchParams } from "react-router";

import { safeNext } from "@/lib/safeNext";

/** Placeholder until accounts (phase 1, PR 2) brings password + TOTP sign-in. */
export function LoginPage() {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  return (
    <main className="grid min-h-screen place-items-center bg-surface-muted p-6">
      <section className="w-full max-w-sm rounded-xl border border-border bg-surface p-8 shadow-sm">
        <h1 className="text-lg font-semibold text-ink">Sign in</h1>
        <p className="mt-2 text-sm text-ink-muted">
          Sign-in with password and authenticator code arrives in the next pull request.
        </p>
        <p className="mt-4 text-xs text-ink-muted" data-testid="next-path">
          After sign-in you will return to <code>{next}</code>.
        </p>
      </section>
    </main>
  );
}
