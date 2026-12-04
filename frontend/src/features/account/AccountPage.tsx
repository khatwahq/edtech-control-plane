import { Info, MonitorSmartphone, ServerCrash } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { TableSkeleton } from "@/components/ui/skeleton";
import {
  useRegenerateRecoveryCodesMutation,
  useRevokeSessionMutation,
  useSessionsQuery,
  useStepUpTestMutation,
} from "@/features/auth/authApi";
import { RecoveryCodes } from "@/features/auth/RecoveryCodes";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";

function when(value: string): string {
  return new Date(value).toLocaleString();
}

/**
 * My account and security: only what the API offers the signed-in user. Profile (read only: there is no profile edit
 * endpoint), own sessions (list, sign one out), recovery codes (replace, after the step-up the base query asks for)
 * and a harmless step-up test; and the effective permissions (moved here from Overview). There is no change-password
 * endpoint for a signed-in user (docs/PHASES.md): the password is changed with the reset link from the sign-in page. Recovery codes live only in this page's memory.
 */
export function AccountPage() {
  const me = useMe();
  const sessions = useSessionsQuery();
  const [revoke] = useRevokeSessionMutation();
  const [regenerate, regenerateState] = useRegenerateRecoveryCodesMutation();
  const [testStepUp, testState] = useStepUpTestMutation();
  const [codes, setCodes] = useState<string[] | null>(null);
  const permissions = Object.entries(me.permissions ?? {})
    .filter(([, scope]) => scope === "all" || scope === "own")
    .sort(([a], [b]) => a.localeCompare(b));

  async function replaceCodes() {
    const request = regenerate();
    const result = await request;
    request.reset(); // drop the answer from the API cache: the codes live only in this page's state
    if ("data" in result && result.data) setCodes(result.data.recovery_codes);
  }

  async function runTest() {
    const result = await testStepUp();
    if ("data" in result && result.data?.ok) toast.success("Confirmed. The step-up works.");
  }

  return (
    <div className="max-w-3xl space-y-8">
      <h1 className="text-h3 font-semibold text-ink">My account and security</h1>
      <section className="space-y-2">
        <h2 className="text-body font-semibold text-ink">Profile</h2>
        <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-1 rounded-control border border-border bg-surface p-3 text-label">
          <dt className="text-ink-muted">Name</dt><dd className="text-ink">{me.name || "—"}</dd>
          <dt className="text-ink-muted">Email</dt><dd className="break-all text-ink">{me.email}</dd>
        </dl>
        <p className="text-caption text-ink-muted">
          An Owner changes names and emails. To change your password, sign out and use "Forgot password" on the sign-in
          page.
        </p>
      </section>
      <section aria-labelledby="permissions-heading" className="space-y-2">
        <h2 id="permissions-heading" className="text-body font-semibold text-ink">Your permissions</h2>
        <p className="text-caption text-ink-muted">
          As the server reports them now. &quot;own&quot; means only your own records. The server checks every request.
        </p>
        {permissions.length ? (
          <ul aria-label="Effective permissions" className="divide-y divide-border rounded-control border border-border bg-surface text-label">
            {permissions.map(([key, scope]) => (
              <li key={key} className="flex justify-between gap-4 px-3 py-2">
                <span className="font-mono">{key}</span>
                <span className="text-ink-muted">{scope}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-label text-ink">You have no permissions yet. Ask an Owner for a role.</p>
        )}
      </section>
      {me.dangerous_suspended_until ? (
        <p role="status" className="flex items-start gap-2 rounded-control border border-info bg-info-soft p-3 text-label text-ink">
          <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-info" />
          <span>
            Dangerous permissions are suspended until {when(me.dangerous_suspended_until)} (after a recovery code or an
            authenticator reset).
          </span>
        </p>
      ) : null}

      <section className="space-y-3">
        <h2 className="text-body font-semibold text-ink">Signed-in sessions</h2>
        <p className="text-label text-ink-muted-on-soft">Sign out any session you don't recognise.</p>
        {sessions.isError ? (
          <EmptyState icon={ServerCrash} title="Could not load your sessions" description={describeApiError(sessions.error)}
            action={<Button variant="secondary" onClick={() => void sessions.refetch()}>Try again</Button>} />
        ) : !sessions.data ? (
          <TableSkeleton label="Loading your sessions" rows={2} />
        ) : !sessions.data.length ? (
          <EmptyState icon={MonitorSmartphone} title="No signed-in sessions" />
        ) : (
        <ul aria-label="Signed-in sessions" className="divide-y divide-border rounded-control border border-border bg-surface">
          {sessions.data.map((session) => (
            <li key={session.id} className="flex items-center justify-between gap-4 p-3 text-label">
              <div>
                <div className="font-medium text-ink">
                  {session.ip ?? "unknown address"} {session.current ? <span className="text-primary">(this browser)</span> : null}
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
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-body font-semibold text-ink">Recovery codes</h2>
        <p className="text-label text-ink-muted-on-soft">
          Replacing them asks for an authenticator code first; the old codes stop working and the new ones are shown once.
        </p>
        {codes ? (
          <RecoveryCodes codes={codes} onDone={() => setCodes(null)} />
        ) : (
          <Button variant="secondary" onClick={() => void replaceCodes()} disabled={regenerateState.isLoading}>
            Replace my recovery codes
          </Button>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-body font-semibold text-ink">Confirmation step</h2>
        <p className="text-label text-ink-muted-on-soft">Changes nothing: checks that the authenticator confirmation works.</p>
        <Button variant="secondary" onClick={() => void runTest()} disabled={testState.isLoading}>
          Test the confirmation step
        </Button>
      </section>
    </div>
  );
}
