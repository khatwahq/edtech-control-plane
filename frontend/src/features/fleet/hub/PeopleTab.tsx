import { MoreHorizontal, Plus } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { formatDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { ContactDialog, RemoveContact } from "../Contacts";
import type { ClientDetail, Contact } from "../fleetApi";
import { POLICY_LABELS, labelOf } from "../labels";
import { Card, NotAvailable, Row } from "./parts";

function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/**
 * The People and support tab: the client's contacts on the board's table (added, edited and removed through the same
 * dialogs and writes as the client sheet) and the support terms. The board's support tickets, last-seen times and
 * "Contact the owner" buttons have no data behind them yet (no ticket endpoint; contact details never go into a link),
 * so they are not drawn.
 */
export function PeopleTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const canManage = hasPermission(me, "clients.manage");
  const archived = client.status === "archived";
  const editable = canManage && !archived;
  const [editing, setEditing] = useState<Contact | "new" | null>(null);
  const [removing, setRemoving] = useState<Contact | null>(null);
  const cols = cn("grid gap-x-3", editable
    ? "grid-cols-[minmax(0,1.5fr)_minmax(0,0.9fr)_128px_minmax(0,1.3fr)_28px]"
    : "grid-cols-[minmax(0,1.5fr)_minmax(0,0.9fr)_128px_minmax(0,1.3fr)]");
  const head = "text-[12px] font-medium text-t3 ar:text-[12.5px]";

  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        <Card
          title={tx("People on the platform")}
          action={editable && (
            <Button variant="secondary" size="compact" onClick={() => setEditing("new")}>
              <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add person")}
            </Button>
          )}
        >
          {archived && canManage && <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx("Restore the client to change its contacts.")}</span>}
          {client.contacts.length === 0 ? (
            <NotAvailable>{tx("No contacts yet")}</NotAvailable>
          ) : (
            <div role="table" aria-label={tx("People on the platform")} className="rounded-xl border border-line px-1.5 pb-2 pt-1.5">
              <div role="row" className={cn(cols, "border-b border-line px-3 py-2.5")}>
                <div role="columnheader" className={head}>{tx("Person")}</div>
                <div role="columnheader" className={head}>{tx("Role")}</div>
                <div role="columnheader" className={head}>{tx("Phone")}</div>
                <div role="columnheader" className={head}>{tx("Email")}</div>
                {editable && <span role="presentation" />}
              </div>
              <div className="flex flex-col gap-0.5 pt-1">
                {client.contacts.map((contact) => (
                  <div key={contact.id} role="row" className={cn(cols, "min-h-[50px] items-center rounded-[10px] px-3")}>
                    <div role="cell" className="flex min-w-0 items-center gap-2.5">
                      <span aria-hidden="true" className="flex size-7 shrink-0 items-center justify-center rounded-full bg-track text-[11px] font-semibold text-t2">{initialsOf(contact.name)}</span>
                      <span className="min-w-0 break-words text-[13.5px] font-medium text-t1">{contact.name}</span>
                    </div>
                    <span role="cell" className="min-w-0 break-words text-[13.5px] text-t2">{contact.role_label || "—"}</span>
                    <span role="cell" dir="ltr" className="text-start">{contact.phone ? <Mono className="text-[12px] text-t3">{contact.phone}</Mono> : <span className="text-t3">—</span>}</span>
                    <span role="cell" dir="ltr" title={contact.email} className="min-w-0 truncate text-start text-[12px] text-t3">{contact.email || "—"}</span>
                    {editable && (
                      <div role="cell" className="flex justify-end">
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
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        <Card title={tx("Support")}>
          <div className="flex flex-col">
            <Row first label={tx("When support ends")}><span className="text-[13px] text-t2">{tx(labelOf(POLICY_LABELS, client.support_policy))}</span></Row>
            <Row label={tx("Support until")}><span className="text-[13px] text-t2">{client.support_until ? formatDayIn(client.support_until, language) : "—"}</span></Row>
            <div className="flex flex-col gap-1.5 border-t border-line py-2.5">
              <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx("WhatsApp group link")}</span>
              {client.support_whatsapp_url
                ? <code dir="ltr" className="select-all break-all text-start font-mono text-[12px] text-t2">{client.support_whatsapp_url}</code>
                : <span className="text-[13px] text-t3">{tx("Not set")}</span>}
            </div>
          </div>
        </Card>
      </div>
      {editable && <ContactDialog client={client} contact={editing === "new" ? undefined : editing ?? undefined} open={editing !== null} onOpenChange={(open) => { if (!open) setEditing(null); }} />}
      {editable && removing && <RemoveContact client={client} contact={removing} open onOpenChange={(open) => { if (!open) setRemoving(null); }} />}
    </div>
  );
}
