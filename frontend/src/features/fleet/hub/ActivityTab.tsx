import { useSearchParams } from "react-router";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { BusinessView } from "./ActivityBusiness";
import { ChangesView } from "./ActivityChanges";
import { useActivityAccess } from "./activityAccess";

/**
 * The Activity tab: Changes (what changed for this client, from the audit log) and Business (the client's own numbers).
 * Each view is offered only with the permission its endpoint asks for; with one of them there is no switch.
 */
export function ActivityTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const access = useActivityAccess();
  const [params, setParams] = useSearchParams();
  const view = (params.get("view") === "business" && access.business) || !access.changes ? "business" : "changes";
  const choose = (value: string) => setParams(value === "business" ? { tab: "activity", view: "business" } : { tab: "activity" }, { replace: true });
  const hint = view === "business" ? "How the client business is doing. Counts and totals only, never student names." : "What changed on this client's own record, payments and settings. Servers and deployments are not listed here yet.";
  return (
    <div className="flex flex-col gap-6 leading-[normal]">
      {access.changes && access.business && (
        <div className="flex flex-wrap items-center gap-3">
          <SegmentedControl size="sm" className="[&>button]:h-[22px]" label={tx("Activity view")} value={view} onValueChange={choose}
            options={[{ value: "business", label: tx("Business · section") }, { value: "changes", label: tx("Changes") }]} />
          <span className="min-w-0 text-meta text-t3">{tx(hint)}</span>
        </div>
      )}
      {view === "business" ? <BusinessView clientId={client.id} /> : <ChangesView client={client} />}
    </div>
  );
}
