import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { SheetBody, SheetFrame } from "@/components/ui/form-sheet";
import { ServerSetup } from "@/features/onboarding/ServerSetup";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

/**
 * "Prepare server" (GAP 4, docs/design/prepare-server.md §4), Owners only (the API refuses anyone else; this button is
 * only shown to them). The steps are the wizard's own, one after the other: the key to add and the release; the
 * server's fingerprint to compare and confirm; the setup, once the hold is over; ok with the first deploy offered, or
 * the failure with its log.
 */
export function PrepareServer({ server }: { server: { id: string; label: string } }) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="sm">{fill("Prepare server")}</Button></DialogTrigger>
      {open && (
        <SheetFrame title={fill("Prepare {name}", { name: server.label })} description={fill("The panel sets a new server up as root, once. Each step is recorded in the audit log.")}>
          <SheetBody>
            <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("The panel sets a new server up as root, once. Each step is recorded in the audit log.")}</p>
            <ServerSetup serverId={server.id} part="whole" />
          </SheetBody>
        </SheetFrame>
      )}
    </Dialog>
  );
}
