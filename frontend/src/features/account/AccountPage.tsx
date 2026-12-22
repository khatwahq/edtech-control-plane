import { Info, MonitorSmartphone, ServerCrash } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import {
  useDevicesQuery,
  useRegenerateRecoveryCodesMutation,
  useRevokeAllDevicesMutation,
  useRevokeDeviceMutation,
  useRevokeSessionMutation,
  useSessionsQuery,
  useStepUpTestMutation,
} from "@/features/auth/authApi";
import { RecoveryCodes } from "@/features/auth/RecoveryCodes";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExact } from "@/lib/datetime";

function when(value: string): string {
  return formatExact(value);
}

/**
 * My account and security: only what the API offers the signed-in user. Profile (read only: there is no profile edit
 * endpoint), own sessions (list, sign one out), recovery codes (replace, after the step-up the base query asks for)
 * and a harmless step-up test; and the effective permissions (moved here from Overview). There is no change-password
 * endpoint for a signed-in user (docs/PHASES.md): the password is changed with the reset link from the sign-in page. Recovery codes live only in this page's memory.
 */
export function AccountPage() {
  const me = useMe();
  const { t } = useT();
  const sessions = useSessionsQuery();
  const [revoke] = useRevokeSessionMutation();
  const devices = useDevicesQuery();
  const [revokeDevice, revokeDeviceState] = useRevokeDeviceMutation();
  const [revokeAllDevices, revokeAllDevicesState] = useRevokeAllDevicesMutation();
  const revokingDevices = revokeDeviceState.isLoading || revokeAllDevicesState.isLoading || devices.isFetching;
  const deviceError = revokeDeviceState.error ?? revokeAllDevicesState.error;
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
    <div className="mx-auto w-full max-w-5xl space-y-6 py-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold text-gray-900">My account and security</h1>
        <p className="text-sm text-gray-600">Your profile, your permissions, where you are signed in, and your recovery codes.</p>
      </header>
      <section className="space-y-3 rounded-lg border bg-white p-4">
        <h2 className="font-medium text-gray-900">Profile</h2>
        <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-gray-600">Name</dt><dd className="text-gray-900">{me.name || "—"}</dd>
          <dt className="text-gray-600">Email</dt><dd className="break-all text-gray-900">{me.email}</dd>
        </dl>
        <p className="text-xs text-gray-500">
          An Owner changes names and emails. To change your password, sign out and use "Forgot password" on the sign-in
          page.
        </p>
      </section>
      <section aria-labelledby="permissions-heading" className="space-y-3 rounded-lg border bg-white p-4">
        <h2 id="permissions-heading" className="font-medium text-gray-900">Your permissions</h2>
        <p className="text-xs text-gray-500">
          As the server reports them now. &quot;own&quot; means only your own records. The server checks every request.
        </p>
        {permissions.length ? (
          <ul aria-label="Effective permissions" className="divide-y rounded-md border text-sm">
            {permissions.map(([key, scope]) => (
              <li key={key} className="flex justify-between gap-4 px-3 py-2">
                <span className="font-mono">{key}</span>
                <Badge variant="secondary">{scope}</Badge>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-gray-900">You have no permissions yet. Ask an Owner for a role.</p>
        )}
      </section>
      {me.dangerous_suspended_until ? (
        <p role="status" className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-gray-900">
          <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
          <span>
            Dangerous permissions are suspended until {when(me.dangerous_suspended_until)} (after a recovery code or an
            authenticator reset).
          </span>
        </p>
      ) : null}

      <section className="space-y-3 rounded-lg border bg-white p-4">
        <h2 className="font-medium text-gray-900">Signed-in sessions</h2>
        <p className="text-sm text-gray-600">Sign out any session you don't recognise.</p>
        {sessions.isError ? (
          <EmptyState icon={ServerCrash} title="Could not load your sessions" description={describeApiError(sessions.error)}
            action={<Button variant="outline" onClick={() => void sessions.refetch()}>Try again</Button>} />
        ) : !sessions.data ? (
          <TableSkeleton label="Loading your sessions" rows={2} />
        ) : !sessions.data.length ? (
          <EmptyState icon={MonitorSmartphone} title="No signed-in sessions" />
        ) : (
        <ul aria-label="Signed-in sessions" className="space-y-3">
          {sessions.data.map((session) => (
            <li key={session.id} className="flex flex-col gap-3 rounded-lg border bg-white p-4 sm:flex-row sm:items-center">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="font-medium text-gray-900">
                  {session.ip ?? "unknown address"} {session.current ? <span className="text-primary-text">(this browser)</span> : null}
                </div>
                <div className="text-sm text-gray-600">
                  Signed in {when(session.created_at)} · last seen {when(session.last_seen_at)}
                </div>
                {session.trusted_device ? <div className="text-xs text-gray-500">{t("account.devices.sessionNote")}</div> : null}
              </div>
              {session.current ? null : (
                <Button variant="outline" size="sm" className="text-red-600 hover:text-red-700" onClick={() => void revoke(session.id)}>
                  Sign out
                </Button>
              )}
            </li>
          ))}
        </ul>
        )}
      </section>

      <section aria-labelledby="trusted-devices-heading" className="space-y-3 rounded-lg border bg-white p-4">
        <div className="flex items-center justify-between gap-3">
          <h2 id="trusted-devices-heading" className="font-medium text-gray-900">{t("account.devices.title")}</h2>
          {devices.data?.length ? (
            <Button variant="outline" size="sm" className="text-red-600 hover:text-red-700" disabled={revokingDevices}
              onClick={() => {
                revokeDeviceState.reset();
                void revokeAllDevices();
              }}>
              {t("account.devices.revokeAll")}
            </Button>
          ) : null}
        </div>
        <p className="text-sm text-gray-600">{t("account.devices.intro")}</p>
        <ul className="list-disc space-y-1 ps-5 text-xs text-gray-500">
          <li>{t("account.devices.noteRisky")}</li>
          <li>{t("account.devices.noteSignOut")}</li>
        </ul>
        {deviceError && <p role="alert" className="text-sm text-red-600">{describeApiError(deviceError)}</p>}
        {devices.isError ? (
          <EmptyState icon={ServerCrash} title={t("account.devices.loadError")} description={describeApiError(devices.error)}
            action={<Button variant="outline" onClick={() => void devices.refetch()}>{t("account.devices.retry")}</Button>} />
        ) : !devices.data ? (
          <TableSkeleton label={t("account.devices.loading")} rows={2} />
        ) : !devices.data.length ? (
          <EmptyState icon={MonitorSmartphone} title={t("account.devices.empty")} />
        ) : (
          <ul aria-label={t("account.devices.listLabel")} className="space-y-3">
            {devices.data.map((device) => (
              <li key={device.id} className="flex flex-col gap-3 rounded-lg border bg-white p-4 sm:flex-row sm:items-center">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2 font-medium text-gray-900">
                    {device.label}
                    {device.current ? <Badge variant="secondary">{t("account.devices.thisDevice")}</Badge> : null}
                  </div>
                  <div className="text-sm text-gray-600">
                    {t("account.devices.usage", { lastUsed: when(device.last_used_at), expires: when(device.expires_at) })}
                  </div>
                </div>
                <Button variant="outline" size="sm" className="text-red-600 hover:text-red-700" disabled={revokingDevices}
                  onClick={() => {
                    revokeAllDevicesState.reset();
                    void revokeDevice(device.id);
                  }}>
                  {t("account.devices.revoke")}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="space-y-3 rounded-lg border bg-white p-4">
        <h2 className="font-medium text-gray-900">Recovery codes</h2>
        <p className="text-sm text-gray-600">
          Replacing them asks for an authenticator code first; the old codes stop working and the new ones are shown once.
        </p>
        {codes ? (
          <RecoveryCodes codes={codes} onDone={() => setCodes(null)} />
        ) : (
          <Button variant="outline" onClick={() => void replaceCodes()} disabled={regenerateState.isLoading}>
            Replace my recovery codes
          </Button>
        )}
      </section>

      <section className="space-y-3 rounded-lg border bg-white p-4">
        <h2 className="font-medium text-gray-900">Confirmation step</h2>
        <p className="text-sm text-gray-600">Changes nothing: checks that the authenticator confirmation works.</p>
        <Button variant="outline" onClick={() => void runTest()} disabled={testState.isLoading}>
          Test the confirmation step
        </Button>
      </section>
    </div>
  );
}
