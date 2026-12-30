import { MoreHorizontal } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useArchiveClientMutation } from "../fleetApi";

/** The page's rarer actions (clients.manage): archive the client, or bring an archived one back. Each asks first. */
export function ArchiveMenu({ client }: { client: ClientDetail }) {
  const fill = useFilledBoardText();
  const [archive] = useArchiveClientMutation();
  const [asking, setAsking] = useState(false);
  const archived = client.status === "archived";
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="secondary" aria-label={fill("More actions")} className="px-2"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => setAsking(true)}>{fill(archived ? "Restore client" : "Archive client")}</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {archived ? (
        <ConfirmAction key="restore" open={asking} onOpenChange={setAsking} title={fill("Restore {name}?", { name: client.name })} confirmLabel="Restore client" success="Client restored."
          description={<p>{fill("The client comes back as active, with its servers and contacts as they were.")}</p>}
          version={client.version} run={(version) => archive({ id: client.id, version, restore: true })} />
      ) : (
        <ConfirmAction key="archive" open={asking} onOpenChange={setAsking} danger title={fill("Archive {name}?", { name: client.name })} confirmLabel="Archive client" success="Client archived."
          description={(
            <>
              <p>{fill("An archived client is kept for history and hidden from the default list. Nothing is deleted, and it can be restored.")}</p>
              <p>{fill("Its servers stay assigned; no server can be newly assigned to it while it is archived.")}</p>
            </>
          )}
          version={client.version} run={(version) => archive({ id: client.id, version })} />
      )}
    </>
  );
}
