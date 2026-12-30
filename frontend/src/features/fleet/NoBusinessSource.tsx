import { useBoardText } from "@/pages/designV2/useBoardText";

import { PartNote } from "./sheetParts";

/**
 * The "no business source" warning (design/observability.md §7.3): the client has two or more servers in service
 * (ready or in maintenance) and none is chosen to count its business numbers, so the panel does not guess and none
 * are counted until someone with servers.manage chooses one. A flag only: it shows no business number, so client
 * readers see it too.
 */
export function NoBusinessSource() {
  const tx = useBoardText();
  return (
    <div role="status">
      <PartNote tone="warn" title={tx("No business source.")}>
        <p className="m-0">{tx("This client has more than one server in service (ready or in maintenance) and none is chosen to count its business numbers, so no new numbers are counted. Staff who manage servers can choose one on that server's sheet.")}</p>
      </PartNote>
    </div>
  );
}
