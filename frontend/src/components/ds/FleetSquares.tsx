import { cn } from "@/lib/utils";

import type { Status } from "./Dot";

const COLOUR: Record<Status, string> = {
  danger: "bg-danger",
  warning: "bg-warning",
  success: "bg-success",
  neutral: "bg-neutral-dot",
};

export interface FleetServer {
  id: string;
  name: string;
  status: Status;
}

/** Fleet health: one 18 px square, radius 5, per server, coloured by its status. `statusLabel` names the colour for a screen reader. */
export function FleetSquares({ servers, statusLabel, className }: { servers: FleetServer[]; statusLabel: (status: Status) => string; className?: string }) {
  return (
    <ul className={cn("flex flex-wrap gap-[5px]", className)}>
      {servers.map((server) => (
        <li key={server.id} title={server.name} aria-label={`${server.name}: ${statusLabel(server.status)}`} data-status={server.status}
          className={cn("size-[18px] rounded-sm", COLOUR[server.status])} />
      ))}
    </ul>
  );
}
