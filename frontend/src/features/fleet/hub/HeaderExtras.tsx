import { ArrowRight } from "lucide-react";
import { Link } from "react-router";

import { clientFinanceReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { HEALTH_TEXT, STEP_LABELS, type Health, stepPath, useClientHealth, useNextStep } from "./hubData";

const HEALTH_TONE: Record<Health, BadgeTone> = { down: "bad", warn: "warn", ok: "ok" };

/**
 * The client's health, from the monitoring state of its own servers: down or silent beats degraded beats ok. Nothing is
 * drawn without a server reader, while loading, on an error, with no server, or when every server is only in
 * maintenance or unknown.
 */
export function HealthChip({ clientId, className }: { clientId: string; className?: string }) {
  const tx = useBoardText();
  const { overall } = useClientHealth(clientId);
  return overall ? <StatusBadge tone={HEALTH_TONE[overall]} dot className={className}>{tx(HEALTH_TEXT[overall])}</StatusBadge> : null;
}

/** "Next step: …": the first onboarding check that is neither ok nor off. Hidden without onboarding access or a row, and when none is left. */
export function NextStepButton({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const me = useMe();
  const { next } = useNextStep(clientId);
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
