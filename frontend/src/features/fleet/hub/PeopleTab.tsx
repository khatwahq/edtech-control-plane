import { ArrowRight, Bell, MoreHorizontal, Phone, Plus } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { ContactDialog, RemoveContact } from "../Contacts";
import type { ClientDetail, Contact } from "../fleetApi";
import { Card, NotAvailable } from "./parts";

function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/** A piece with no backend yet: kept in its place as the board draws it, disabled, with a short "Soon" tooltip. */
function SoonHint({ label, block, children }: { label: string; block?: boolean; children: ReactNode }) {
  return (
    <TooltipProvider>
      <Tooltip content={label}>
        <span tabIndex={0} className={cn(block ? "block" : "inline-flex", "rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring")}>{children}</span>
      </Tooltip>
    </TooltipProvider>
  );
}

/**
 * The People and support tab: the client's contacts on the board's table (added, edited and removed through the same
 * dialogs and writes as the client sheet). The board's Last seen column, support tickets, "Open support inbox" and
 * "Contact the owner" card have no backend yet: they stay in place, disabled, with a "Soon" tooltip.
 */
export function PeopleTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const me = useMe();
  const canManage = hasPermission(me, "clients.manage");
  const archived = client.status === "archived";
  const editable = canManage && !archived;
  const [editing, setEditing] = useState<Contact | "new" | null>(null);
  const [removing, setRemoving] = useState<Contact | null>(null);
  const cols = "grid grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_150px_120px_40px] gap-x-4";
  const head = "text-[12px] font-medium text-t3";
  const soon = tx("Soon");

  return (
    <div className="grid grid-cols-1 items-start gap-6 min-[1360px]:grid-cols-[minmax(0,1fr)_340px] [line-height:normal]">
      <div className="flex min-w-0 flex-col gap-5">
        <Card
          title={tx("People on the platform")}
          action={editable && (
            <Button variant="secondary" size="compact" onClick={() => setEditing("new")}>
              <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add person")}
            </Button>
          )}
        >
          {archived && canManage && <span className="text-meta text-t3">{tx("Restore the client to change its contacts.")}</span>}
          {client.contacts.length === 0 ? (
            <NotAvailable>{tx("No contacts yet")}</NotAvailable>
          ) : (
            <div role="table" aria-label={tx("People on the platform")} className="overflow-x-auto rounded-xl border border-line px-1.5 pb-2 pt-1.5"><div role="presentation" className="min-w-[640px]">
              <div role="row" className={cn(cols, "border-b border-line px-4 py-2.5")}>
                <div role="columnheader" className={head}>{tx("Person")}</div>
                <div role="columnheader" className={head}>{tx("Role")}</div>
                <div role="columnheader" className={head}>{tx("WhatsApp")}</div>
                <div role="columnheader" className={head}>{tx("Last seen")}</div>
                <span role="presentation" />
              </div>
              <div className="flex flex-col gap-0.5 pt-1">
                {client.contacts.map((contact) => (
                  <div key={contact.id} role="row" className={cn(cols, "min-h-[50px] items-center rounded-lg px-4")}>
                    <div role="cell" title={contact.email || undefined} className="flex min-w-0 items-center gap-2.5">
                      <span aria-hidden="true" className="flex size-7 shrink-0 items-center justify-center rounded-full bg-track text-[11px] font-semibold text-t2">{initialsOf(contact.name)}</span>
                      <span className="min-w-0 break-words text-[13.5px] font-medium text-t1 ar:text-[14px]">{contact.name}</span>
                    </div>
                    <span role="cell" className="min-w-0 break-words text-[13.5px] text-t2 ar:text-[14px]">{contact.role_label ? tx(contact.role_label) : "—"}</span>
                    <span role="cell" dir="ltr" className="text-start">{contact.phone ? <Mono className="text-[12px] text-t3">{contact.phone}</Mono> : <span className="text-t3">—</span>}</span>
                    <span role="cell"><SoonHint label={soon}><span aria-disabled="true" className="whitespace-nowrap font-mono text-[12px] tabular-nums text-t3 opacity-45 ar:font-sans">—</span></SoonHint></span>
                    <div role="cell" className="flex justify-end">
                      {editable && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon" aria-label={`${tx("Actions")}: ${contact.name}`} className="size-6 text-t3">
                              <MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem onSelect={() => setEditing(contact)}>{tx("Edit")}</DropdownMenuItem>
                            <DropdownMenuItem onSelect={() => setRemoving(contact)}>{tx("Remove")}</DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div></div>
          )}
        </Card>
      </div>
      <div className="grid min-w-0 grid-cols-1 items-start gap-5 min-[900px]:grid-cols-2 min-[1360px]:grid-cols-1">
        <Card
          title={tx("Support")}
          action={(
            <SoonHint label={soon}>
              <Button variant="secondary" size="compact" disabled>
                <ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Open support inbox")}
              </Button>
            </SoonHint>
          )}
        >
          <SoonHint label={soon}>
            <div role="list" aria-label={tx("Support")} className="flex flex-col opacity-45">
              {[0, 1].map((index) => (
                <div key={index} role="listitem" className={cn("flex min-h-11 items-center gap-3", index > 0 && "mt-1.5 border-t border-line pt-[11px]")}>
                  <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", index === 0 ? "bg-warn-tint" : "bg-soft")}><Bell aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", index === 0 ? "text-warn-text" : "text-t2")} /></span>
                  <div className="flex min-w-0 flex-1 flex-col gap-[3px]">
                    <span aria-hidden="true" className="flex h-9 w-[140px] flex-col justify-around"><span className="h-2.5 w-full rounded-full bg-track" /><span className="h-2.5 w-[100px] rounded-full bg-track" /></span>
                    <span aria-hidden="true" className="flex h-[13.5px] items-center"><span className="h-2 w-[110px] rounded-full bg-track" /></span>
                  </div>
                  <span aria-hidden="true" className="flex items-center gap-2.5"><span className="h-[22px] w-[52px] rounded-full bg-track" /><span className="h-2.5 w-10 rounded-full bg-track" /></span>
                </div>
              ))}
            </div>
          </SoonHint>
        </Card>
        <Card title={tx("Contact the owner")}>
          <div className="flex flex-col gap-2.5">
            <SoonHint label={soon} block><Button variant="secondary" className="w-full justify-center" disabled><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Message on WhatsApp")}</Button></SoonHint>
            <SoonHint label={soon} block><Button variant="ghost" className="w-full justify-center" disabled><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Call · rule")}</Button></SoonHint>
            <span className="text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{tx("Replies come back to the Support inbox.")}</span>
          </div>
        </Card>
      </div>
      {editable && <ContactDialog client={client} contact={editing === "new" ? undefined : editing ?? undefined} open={editing !== null} onOpenChange={(open) => { if (!open) setEditing(null); }} />}
      {editable && removing && <RemoveContact client={client} contact={removing} open onOpenChange={(open) => { if (!open) setRemoving(null); }} />}
    </div>
  );
}
