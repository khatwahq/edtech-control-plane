import { ArrowRight } from "lucide-react";
import { Link } from "react-router";

import { onboardReaders, clientFinanceReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { clientContractsPath } from "@/features/finance/financeApi";
import { clientBrandPath } from "@/features/onboarding/brandEditApi";
import { useGetOnboardingChecksQuery, useGetOnboardingsQuery } from "@/features/onboarding/onboardingApi";
import { useGetFleetStatusQuery } from "@/features/status/statusApi";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { clientSheetPath } from "../clientPath";

/**
 * The client's health, from the monitoring state of its own servers (the source the fleet status page uses): down or
 * silent beats degraded beats ok. Nothing is drawn without a server reader, while loading, on an error, with no server,
 * or when every server is only in maintenance or unknown.
 */
export function HealthChip({ clientId, className }: { clientId: string; className?: string }) {
  const tx = useBoardText();
  const me = useMe();
  const allowed = serverReaders.some((key) => hasPermission(me, key));
  const rows = useGetFleetStatusQuery({ state: "", client: clientId, provider: "" }, { skip: !allowed }).currentData?.results;
  if (!allowed || !rows) return null;
  const states = rows.filter((row) => row.client_id === clientId).map((row) => row.state);
  const shown: { tone: BadgeTone; text: string } | null = states.some((state) => state === "down" || state === "silent") ? { tone: "bad", text: tx("Down") }
    : states.includes("degraded") ? { tone: "warn", text: tx("Warning") }
    : states.includes("ok") ? { tone: "ok", text: tx("Healthy") }
    : null;
  return shown ? <StatusBadge tone={shown.tone} dot className={className}>{shown.text}</StatusBadge> : null;
}

const STEP_LABELS: Record<string, string> = {
  client: "Client details", contract: "Contract", payment: "Payment", server: "Server", server_setup: "Server setup",
  server_confirm: "Server confirmation", domain: "Domain", team_access: "Team access", recovery_key: "Recovery key",
  prepare: "Preparation", brand: "Brand", deploy: "Deploy",
};

/** Where each step is done: only routes that exist. */
function stepPath(step: string, clientId: string, readsFinance: boolean): string {
  const hub = `/clients/${encodeURIComponent(clientId)}`;
  switch (step) {
    case "contract":
    case "payment": return readsFinance ? clientContractsPath(clientId) : clientSheetPath(clientId);
    case "server":
    case "server_setup":
    case "server_confirm":
    case "domain":
    case "recovery_key":
    case "prepare": return `${hub}?tab=platform`;
    case "team_access": return clientSheetPath(clientId);
    case "brand": return clientBrandPath(clientId);
    case "deploy": return `${hub}?tab=platform`;
    default: return clientSheetPath(clientId);
  }
}

/** "Next step: …": the first onboarding check that is neither ok nor off. Hidden without onboarding access or a row, and when none is left. */
export function NextStepButton({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const me = useMe();
  const allowed = onboardReaders.some((key) => hasPermission(me, key));
  const onboardings = useGetOnboardingsQuery(undefined, { skip: !allowed }).currentData?.results;
  const onboardingId = onboardings?.find((row) => row.client.id === clientId)?.id;
  const checks = useGetOnboardingChecksQuery(onboardingId ?? "", { skip: !onboardingId }).currentData?.results;
  const next = checks?.find((check) => check.status !== "ok" && check.status !== "off");
  if (!next) return null;
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key));
  return (
    <Button asChild>
      <Link to={stepPath(next.step, clientId, readsFinance)}>
        {tx("Next step")}: {tx(STEP_LABELS[next.step] ?? next.step)}
        <ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />
      </Link>
    </Button>
  );
}
