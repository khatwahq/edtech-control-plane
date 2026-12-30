import { Link } from "react-router";

import { clientFinanceReaders } from "@/components/layout/navigation";
import { Day } from "@/components/ui/day";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { SalesHistoryLink } from "@/features/crm/SalesHistoryLink";
import { clientContractsPath } from "@/features/finance/financeApi";
import { useT } from "@/i18n";
import { formatDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { KIND_LABELS, POLICY_LABELS, labelOf } from "../labels";
import { AttentionNote, EligibilityBadge } from "../ReleaseLinks";
import { Code, Fact, Facts, PartNote } from "../sheetParts";
import { Card } from "./parts";

/** The terms the client is served on: its support and contract dates, whether it may be updated, and the staff's notes. */
export function SupportCard({ client }: { client: ClientDetail }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key));
  const { contract_start: start, contract_end: end } = client;
  return (
    <Card title={fill("Support and contract")} action={(
      <span className="flex flex-wrap gap-x-4 gap-y-1">
        {hasPermission(me, "clients.business_metrics") && <Link to={businessPath(client.id)} className="text-[13px] font-medium text-primary-text hover:underline">{fill("Business numbers")}</Link>}
        <SalesHistoryLink clientId={client.id} />
      </span>
    )}>
      <Facts label={fill("Support and contract")}>
        <Fact label={fill("Support policy")}>{fill(labelOf(POLICY_LABELS, client.support_policy))}</Fact>
        <Fact label={fill("Support until")}><Day value={client.support_until} /></Fact>
        <Fact label={fill("Contract")}>
          {start && end ? <><Day value={start} /> – <Day value={end} /></>
            : start ? fill("From {day}, with no end date", { day: formatDayIn(start, language) })
            : end ? fill("Until {day}, with no start date", { day: formatDayIn(end, language) })
            : <><span>—</span>{readsFinance && <Link to={clientContractsPath(client.id)} className="ms-3 text-primary-text underline-offset-4 hover:underline">{fill("Record the contract")}</Link>}</>}
        </Fact>
        <Fact label={fill("Updates")}><EligibilityBadge eligibility={client.update_eligibility} /></Fact>
        {client.pinned_release_tag && <Fact label={fill("Pinned release")}><Code>{client.pinned_release_tag}</Code></Fact>}
        <Fact label={fill("Kind")}>{fill(labelOf(KIND_LABELS, client.kind))}</Fact>
        <Fact label={fill("Slug · section")}><Code>{client.slug}</Code></Fact>
        <Fact label={fill("Notes")}>{client.notes ? <span dir="auto" className="block whitespace-pre-wrap text-start">{client.notes}</span> : "—"}</Fact>
      </Facts>
      <AttentionNote attention={client.pin_attention} />
      <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{fill("Enforced by the deploy engine: a client that may not receive updates gets no deployment.")}</p>
      {client.stage === "live" && client.status === "active" && (
        <PartNote tone="info"><p className="m-0">{fill("This client is live: its servers cannot be unassigned, decommissioned or archived until the client is suspended or archived.")}</p></PartNote>
      )}
    </Card>
  );
}
