import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import {
  useRegenerateRecoveryCodesMutation,
  useRevokeSessionMutation,
  useSessionsQuery,
  useStepUpTestMutation,
} from "@/features/auth/authApi";
import { RecoveryCodes } from "@/features/auth/RecoveryCodes";
import { useMe } from "@/features/auth/useMe";

function when(value: string): string {
  return new Date(value).toLocaleString();
}

/** The user's own sessions (list, revoke), recovery codes (replace, step-up) and a harmless step-up test. */
export function SecurityPage() {
  const me = useMe();
  const sessions = useSessionsQuery();
  const [revoke] = useRevokeSessionMutation();
  const [regenerate, regenerateState] = useRegenerateRecoveryCodesMutation();
  const [testStepUp, testState] = useStepUpTestMutation();
  const [codes, setCodes] = useState<string[] | null>(null);

  async function replaceCodes() {
    const result = await regenerate();
    if ("data" in result && result.data) setCodes(result.data.recovery_codes);
  }

  async function runTest() {
    const result = await testStepUp();
    if ("data" in result && result.data?.ok) toast.success("Confirmed. The step-up works.");
  }

  return (
    <div className="max-w-3xl space-y-8">
      <h1 className="text-xl font-semibold text-ink">Account security</h1>
      {me.dangerous_suspended_until ? (
        <p role="status" className="rounded-md bg-brand-soft p-3 text-sm text-ink">
          Dangerous permissions are suspended until {when(me.dangerous_suspended_until)} (after a recovery code or an
          authenticator reset).
        </p>
      ) : null}

      <section className="space-y-3">
        <h2 className="text-base font-semibold text-ink">Signed-in sessions</h2>
        {sessions.isLoading ? <Spinner /> : null}
        <ul className="divide-y divide-border rounded-md border border-border bg-surface">
          {(sessions.data ?? []).map((session) => (
            <li key={session.id} className="flex items-center justify-between gap-4 p-3 text-sm">
              <div>
                <div className="font-medium text-ink">
                  {session.ip ?? "unknown address"} {session.current ? <span className="text-brand">(this browser)</span> : null}
                </div>
                <div className="text-ink-muted">
                  Signed in {when(session.created_at)} · last seen {when(session.last_seen_at)}
                </div>
              </div>
              {session.current ? null : (
                <Button variant="secondary" size="sm" onClick={() => void revoke(session.id)}>
                  Sign out
                </Button>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="space-y-3">
        <h2 className="text-base font-semibold text-ink">Recovery codes</h2>
        {codes ? (
          <RecoveryCodes codes={codes} onDone={() => setCodes(null)} />
        ) : (
          <Button variant="secondary" onClick={() => void replaceCodes()} disabled={regenerateState.isLoading}>
            Replace my recovery codes
          </Button>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-base font-semibold text-ink">Confirmation step</h2>
        <p className="text-sm text-ink-muted">Changes nothing: checks that the authenticator confirmation works.</p>
        <Button variant="secondary" onClick={() => void runTest()} disabled={testState.isLoading}>
          Test the confirmation step
        </Button>
      </section>
    </div>
  );
}
