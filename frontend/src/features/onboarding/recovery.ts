import type { OnboardingCheck, OnboardingDetail, RecoveryServer } from "./onboardingApi";

/**
 * Where the company recovery key stands for this client, from the setup itself. `servers` only once one of them has the
 * key. Null when the panel does not say (an older one): the step then has its check's sentence alone.
 */
export function recoveryOf({ recovery_key: key, recovery_servers: servers = [] }: OnboardingDetail): { fingerprint: string; servers: RecoveryServer[] } | null {
  return key ? { fingerprint: key.fingerprint, servers: servers.some((server) => server.sealed_at) ? servers : [] } : null;
}

/** The step's check, as the setup itself knows it: a panel that names the key, or says there is none, is right about it now. */
export function recoveryCheck(detail: OnboardingDetail, check: OnboardingCheck | undefined): OnboardingCheck | undefined {
  if (detail.recovery_key === undefined) return check;
  const place = { step: "recovery_key", optional: check?.optional, number: check?.number };
  return detail.recovery_key ? { ...place, code: "recovery_key_set", status: "ok" } : { ...place, code: "recovery_key_missing", status: "blocked" };
}

/** Whether a server has the key already: its own line then says so, in place of the check's sentence. */
export const isKeyOnServers = (detail: OnboardingDetail) => Boolean(recoveryOf(detail)?.servers.length);
