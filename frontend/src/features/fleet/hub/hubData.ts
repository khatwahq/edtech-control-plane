import { onboardReaders, serverReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type Payment, clientContractsPath } from "@/features/finance/financeApi";
import { useGetOnboardingChecksQuery, useGetOnboardingsQuery } from "@/features/onboarding/onboardingApi";
import { useGetFleetStatusQuery } from "@/features/status/statusApi";


export type Health = "down" | "warn" | "ok";

/** One server's monitoring state as the three the hub shows; null: maintenance, unknown or no reading. */
export function healthOf(state: string | undefined): Health | null {
  return state === "down" || state === "silent" ? "down" : state === "degraded" ? "warn" : state === "ok" ? "ok" : null;
}

/**
 * The monitoring state of this client's own servers (the source the fleet status page uses). `allowed` is a server
 * reader; `rows` is undefined while loading, on an error and without a reader. One query, shared by the header chip
 * and the Overview.
 */
export function useClientHealth(clientId: string) {
  const me = useMe();
  const allowed = serverReaders.some((key) => hasPermission(me, key));
  const query = useGetFleetStatusQuery({ state: "", client: clientId, provider: "" }, { skip: !allowed });
  const rows = query.currentData?.results.filter((row) => row.client_id === clientId);
  /** The client as a whole: down or silent beats degraded beats ok; null with no server in a known state. */
  const overall: Health | null = !rows ? null : rows.some((row) => healthOf(row.state) === "down") ? "down"
    : rows.some((row) => healthOf(row.state) === "warn") ? "warn" : rows.some((row) => healthOf(row.state) === "ok") ? "ok" : null;
  return { allowed, rows, overall, loading: allowed && query.isLoading, error: query.isError ? query.error : undefined, refetch: query.refetch };
}

export const HEALTH_TEXT: Record<Health, string> = { down: "Down", warn: "Warning", ok: "Healthy" };

export const STEP_LABELS: Record<string, string> = {
  client: "Client details", contract: "Contract", payment: "Payment", server: "Server", server_setup: "Server setup",
  server_confirm: "Server confirmation", domain: "Domain", team_access: "Team access", recovery_key: "Recovery key",
  prepare: "Preparation", brand: "Brand", deploy: "Deploy",
  video: "Video",
};

/** Where each step is done: only routes that exist. */
export function stepPath(step: string, clientId: string, readsFinance: boolean): string {
  const hub = `/clients/${encodeURIComponent(clientId)}`;
  switch (step) {
    case "contract":
    case "payment": return readsFinance ? clientContractsPath(clientId) : hub;
    case "server":
    case "server_setup":
    case "server_confirm":
    case "domain":
    case "recovery_key":
    case "prepare": return `${hub}?tab=platform`;
    case "team_access": return `${hub}?tab=people`;
    case "brand": return `${hub}?tab=brand`;
    case "deploy": return `${hub}?tab=platform`;
    default: return hub;
  }
}

/** The go-live checks of this client, from its onboarding (clients.onboard): the first one neither ok nor off is the next step. */
export function useNextStep(clientId: string) {
  const me = useMe();
  const allowed = onboardReaders.some((key) => hasPermission(me, key));
  const onboardings = useGetOnboardingsQuery(undefined, { skip: !allowed });
  const onboarding = onboardings.currentData?.results.find((row) => row.client.id === clientId);
  const onboardingId = onboarding?.id;
  const checksQuery = useGetOnboardingChecksQuery(onboardingId ?? "", { skip: !onboardingId });
  const checks = checksQuery.currentData?.results.filter((check) => !check.optional); // a step the client may skip is never "next", nor counted
  const index = checks ? checks.findIndex((check) => check.status !== "ok" && check.status !== "off") : -1;
  const next = checks && index >= 0 ? checks[index] : undefined;
  // the API counts the steps, so that this and the wizard say the same number; an older one does not, and its checks are counted
  const counted = next?.number != null && onboarding ? { number: next.number, total: onboarding.steps_total } : { number: index + 1, total: checks?.length ?? 0 };
  const failed = onboardings.isError ? onboardings : checksQuery.isError ? checksQuery : undefined;
  return {
    allowed, checks, next, index, ...counted,
    loading: allowed && (onboardings.isLoading || (!!onboardingId && checksQuery.isLoading)),
    error: failed?.error, refetch: failed?.refetch,
  };
}


/**
 * What the client has paid in the contract's currency: payments less refunds, ignoring a row a reversal cancelled and the
 * reversal rows themselves. null when the total cannot be told honestly: more rows than one page, or another currency.
 */
export function paidMinor(rows: Payment[], more: boolean, currency: string): number | null | "mixed" {
  if (more) return null;
  let total = 0;
  for (const row of rows) {
    if (row.kind === "reversal" || row.reversed_by) continue;
    if (row.currency !== currency) return "mixed";
    total += row.kind === "refund" ? -row.amount_minor : row.amount_minor;
  }
  return total;
}


/** Up to two initials of a name ("Sample Owner" -> "SO"; one word gives one letter). */
export function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/** The contact roles the panel itself uses, as the board's texts; a role a person typed stays as typed. */
export const ROLE_BOARD_TEXT: Record<string, string> = { Owner: "Owner · control", "Admin on the platform": "Admin on the platform" };

/** The client's owner: the contact whose role says Owner (the data has no other marker); undefined when none says so. */
export function ownerOf<T extends { role_label: string }>(contacts: T[]): T | undefined {
  return contacts.find((contact) => /^(owner|المالك|صاحب العميل)$/i.test(contact.role_label.trim()));
}
