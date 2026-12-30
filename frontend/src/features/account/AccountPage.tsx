import { MonitorSmartphone, TriangleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { StatusBadge } from "@/components/ui/status-badge";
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
import { LoadingLine } from "@/features/finance/expenses/states";
import { PERMISSION_GROUPS } from "@/features/rbac/permissionWords";
import { useRoleNames } from "@/features/rbac/staffWords";
import { Card, Columns, HINT, LABEL } from "@/features/settings/parts";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

const ROW = "flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line py-3 first:border-t-0 first:pt-0 last:pb-0";

/** A list that could not load: why, and one button to ask again. */
function Failed({ title, text, again, onRetry }: { title: string; text: string; again: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2">
      <span className={LABEL}>{title}</span>
      <p className={HINT}>{text}</p>
      <Button size="compact" variant="secondary" onClick={onRetry}>{again}</Button>
    </div>
  );
}

/** One session or device: its name and small label, the times under it (one a line on a phone, where a dot would end the first), and its button. */
function Place({ name, mark, note, lines, children }: { name: ReactNode; mark?: string; note?: string; lines: string; children?: ReactNode }) {
  return (
    <li className={ROW}>
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-[9px] bg-soft text-t2"><MonitorSmartphone strokeWidth={1.75} className="size-4" /></span>
      <div className="flex min-w-0 flex-1 basis-[200px] flex-col gap-1">
        <span className="flex flex-wrap items-center gap-2 text-[13.5px] font-medium text-t1">{name}{mark && <StatusBadge tone="blue">{mark}</StatusBadge>}</span>
        <span className="text-[12.5px] leading-[1.6] text-t3">
          {lines.split(" · ").map((part, index) => (
            <span key={index} className="max-[640px]:block">{index > 0 && <span className="max-[640px]:hidden"> · </span>}{part}</span>
          ))}
        </span>
        {note && <span className="text-[12.5px] leading-[1.6] text-t3">{note}</span>}
      </div>
      {children}
    </li>
  );
}

/**
 * My account and security: only what the API offers the signed-in user. Profile (read only: there is no profile edit
 * endpoint), own sessions (list, sign one out), recovery codes (replace, after the step-up the base query asks for)
 * and a harmless step-up test; and the effective permissions (moved here from Overview). There is no change-password
 * endpoint for a signed-in user (docs/PHASES.md): the password is changed with the reset link from the sign-in page. Recovery codes live only in this page's memory.
 */
export function AccountPage() {
  const me = useMe();
  const { t, language } = useT();
  const tx = useBoardText();
  const when = (value: string) => formatExactIn(value, language);
  const said = (error: unknown) => tx(describeApiError(error));
  const sessions = useSessionsQuery();
  const [revoke, revokeState] = useRevokeSessionMutation();
  const devices = useDevicesQuery();
  const [revokeDevice, revokeDeviceState] = useRevokeDeviceMutation();
  const [revokeAllDevices, revokeAllDevicesState] = useRevokeAllDevicesMutation();
  const revokingDevices = revokeDeviceState.isLoading || revokeAllDevicesState.isLoading || devices.isFetching;
  const deviceError = revokeDeviceState.error ?? revokeAllDevicesState.error;
  const [regenerate, regenerateState] = useRegenerateRecoveryCodesMutation();
  const [testStepUp, testState] = useStepUpTestMutation();
  const [codes, setCodes] = useState<string[] | null>(null);
  const held = Object.entries(me.permissions ?? {}).filter(([, scope]) => scope === "all" || scope === "own");
  const known = PERMISSION_GROUPS.map(({ title, texts }) => ({ title: tx(title), rows: held.filter(([key]) => key in texts).map(([key, scope]) => ({ key, scope, text: tx(texts[key]!) })) }));
  const unknown = held.filter(([key]) => !PERMISSION_GROUPS.some(({ texts }) => key in texts)).map(([key, scope]) => ({ key, scope, text: key }));
  const roleNames = useRoleNames();
  const pending = Array.isArray(me.pending_permissions) ? me.pending_permissions : [];
  const nameOf = (key: string) => { const text = PERMISSION_GROUPS.find(({ texts }) => key in texts)?.texts[key]; return text ? tx(text) : key; };
  const groups = [...known, { title: t("account.permissions.other"), rows: unknown }].filter(({ rows }) => rows.length);

  async function replaceCodes() {
    const request = regenerate();
    const result = await request;
    request.reset(); // drop the answer from the API cache: the codes live only in this page's state
    if ("data" in result && result.data) setCodes(result.data.recovery_codes);
  }

  async function runTest() {
    const result = await testStepUp();
    if ("data" in result && result.data?.ok) toast.success(t("account.confirm.done"));
  }

  return (
    <SettingsFrame at="/account" title={t("account.title")}>
      {me.dangerous_suspended_until ? (
        <p role="status" className="m-0 flex items-start gap-2.5 rounded-xl bg-warn-tint px-4 py-3 text-[13.5px] leading-[1.65] text-warn-text">
          <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-4 flex-none" />
          <span>{t("account.suspended", { until: when(me.dangerous_suspended_until) })}</span>
        </p>
      ) : null}
      <Columns>
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={t("account.sessions.title")}>
            <p className={HINT}>{t("account.sessions.intro")}</p>
            <FormError message={revokeState.error ? said(revokeState.error) : null} />
            {sessions.isError ? (
              <Failed title={t("account.sessions.loadError")} text={said(sessions.error)} again={t("account.devices.retry")} onRetry={() => void sessions.refetch()} />
            ) : !sessions.data ? <LoadingLine>{t("account.sessions.loading")}</LoadingLine>
              : !sessions.data.length ? <p className={HINT}>{t("account.sessions.empty")}</p> : (
                <ul aria-label={t("account.sessions.title")} className="m-0 flex list-none flex-col p-0">
                  {sessions.data.map((session) => (
                    <Place key={session.id} name={session.ip ? <bdi dir="ltr" className="font-mono">{session.ip}</bdi> : t("account.sessions.unknown")} mark={session.current ? t("account.sessions.current") : undefined}
                      lines={t("account.sessions.usage", { signedIn: when(session.created_at), lastSeen: when(session.last_seen_at) })} note={session.trusted_device ? t("account.devices.sessionNote") : undefined}>
                      {!session.current && <Button variant="secondary" size="compact" disabled={revokeState.isLoading} onClick={() => void revoke(session.id)}>{t("account.sessions.signOut")}</Button>}
                    </Place>
                  ))}
                </ul>
              )}
          </Card>

          <Card title={t("account.devices.title")} action={devices.data?.length ? (
            <Button variant="secondary" size="compact" disabled={revokingDevices} onClick={() => { revokeDeviceState.reset(); void revokeAllDevices(); }}>{t("account.devices.revokeAll")}</Button>
          ) : null}>
            <div className="flex flex-col gap-1">
              <p className={HINT}>{t("account.devices.intro")}</p>
              <p className={HINT}>{t("account.devices.noteRisky")}</p>
              <p className={HINT}>{t("account.devices.noteSignOut")}</p>
            </div>
            <FormError message={deviceError ? said(deviceError) : null} />
            {devices.isError ? (
              <Failed title={t("account.devices.loadError")} text={said(devices.error)} again={t("account.devices.retry")} onRetry={() => void devices.refetch()} />
            ) : !devices.data ? <LoadingLine>{t("account.devices.loading")}</LoadingLine>
              : !devices.data.length ? <p className={LABEL + " m-0"}>{t("account.devices.empty")}</p> : (
                <ul aria-label={t("account.devices.listLabel")} className="m-0 flex list-none flex-col p-0">
                  {devices.data.map((device) => (
                    <Place key={device.id} name={<span dir="auto">{device.label}</span>} mark={device.current ? t("account.devices.thisDevice") : undefined}
                      lines={t("account.devices.usage", { lastUsed: when(device.last_used_at), expires: when(device.expires_at) })}>
                      <Button variant="secondary" size="compact" disabled={revokingDevices} onClick={() => { revokeAllDevicesState.reset(); void revokeDevice(device.id); }}>{t("account.devices.revoke")}</Button>
                    </Place>
                  ))}
                </ul>
              )}
          </Card>
        </div>

        <div className="flex min-w-0 flex-col gap-5">
          <Card title={t("account.profile.title")}>
            <dl className="m-0 flex flex-col gap-3">
              {([["account.profile.name", me.name || "—"], ["account.profile.email", me.email], ["account.profile.roles", roleNames((me.roles ?? []).map((role) => ({ name: role.name, is_system: Boolean(role.is_system) })))]] as const).map(([label, value]) => (
                <div key={label} className="flex flex-col gap-1"><dt className="text-[12.5px] text-t3">{t(label)}</dt><dd className="m-0 break-words text-[13.5px] font-medium text-t1"><span dir="auto">{value}</span></dd></div>
              ))}
            </dl>
            <p className={HINT}>{t("account.profile.note")}</p>
          </Card>

          <Card title={t("account.recovery.title")}>
            {codes ? <RecoveryCodes codes={codes} onDone={() => setCodes(null)} /> : (
              <>
                <p className={HINT}>{t("account.recovery.intro")}</p>
                <FormError message={regenerateState.error ? said(regenerateState.error) : null} />
                <Button variant="secondary" className="self-start" onClick={() => void replaceCodes()} disabled={regenerateState.isLoading}>{t("account.recovery.replace")}</Button>
              </>
            )}
          </Card>

          <Card title={t("account.confirm.title")}>
            <p className={HINT}>{t("account.confirm.intro")}</p>
            <Button variant="secondary" className="self-start" onClick={() => void runTest()} disabled={testState.isLoading}>{t("account.confirm.test")}</Button>
          </Card>
        </div>
      </Columns>
      <Card title={t("account.permissions.title")}>
        {groups.length ? (
          <>
            <p className={HINT}>{t("account.permissions.intro")}</p>
            <div className="grid grid-cols-1 items-start gap-x-8 gap-y-5 min-[760px]:grid-cols-2">
            {groups.map(({ title, rows }) => (
              <div key={title} className="flex flex-col gap-2">
                <h3 className="m-0 text-[12.5px] font-medium text-t3">{title}</h3>
                <ul aria-label={title} className="m-0 flex list-none flex-col gap-2 p-0">
                  {rows.map(({ key, scope, text }) => (
                    <li key={key} className="flex items-start gap-3 text-[13.5px] leading-[1.6] text-t1">
                      <span className="min-w-0 break-words">{text}</span>
                      {scope === "own" && <StatusBadge className="ms-auto flex-none">{t("account.permissions.own")}</StatusBadge>}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            </div>
          </>
        ) : !pending.length && <p className="m-0 text-[13.5px] text-t1">{t("account.permissions.none")}</p>}
        {pending.length > 0 && (
          <ul aria-label={t("account.pending.title")} className="m-0 flex list-none flex-col gap-2 rounded-lg bg-soft px-3.5 py-3 text-[13.5px] leading-[1.6] text-t1">
            {pending.map(({ key, scope, effective_at }) => <li key={`${key}:${scope}`}>{t(scope === "own" ? "account.pending.own" : "account.pending.all", { permission: nameOf(key), when: when(effective_at) })}</li>)}
          </ul>
        )}
      </Card>
    </SettingsFrame>
  );
}
