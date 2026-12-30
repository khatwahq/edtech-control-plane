import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientRef } from "../reportsApi";

const ALL = "__all__"; // the list keeps "" for "nothing chosen"

/** The client a report is of. A long name keeps its start and ends in dots, in its own direction, and shows whole on hover. */
export function ClientFilter({ clients, value, onChange }: { clients: ClientRef[]; value: string; onChange: (id: string) => void }) {
  const tx = useBoardText();
  const shown = value ? clients.find((client) => client.id === value)?.name : tx("Client: all");
  return (
    <Select value={value || ALL} onValueChange={(next) => onChange(next === ALL ? "" : next)}>
      <SelectTrigger aria-label={tx("Client · section")} title={value ? shown : undefined} className="h-8 w-[170px] [&>span]:min-w-0 [&>span]:line-clamp-none">
        <SelectValue>{shown && <span dir="auto" className="block w-fit max-w-full truncate">{shown}</span>}</SelectValue>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{tx("Client: all")}</SelectItem>
        {clients.map((client) => <SelectItem key={client.id} value={client.id}>{client.name}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}
