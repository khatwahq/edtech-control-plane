import { TriangleAlert } from "lucide-react";

/**
 * The "no business source" warning (design/observability.md §7.3): the client has two or more servers in service
 * (ready or in maintenance) and none is chosen to count its business numbers, so the panel does not guess and none
 * are counted until someone with servers.manage chooses one. A flag only: it shows no business number, so client
 * readers see it too.
 */
export function NoBusinessSource() {
  return (
    <p
      role="status"
      className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"
    >
      <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
      <span>
        <strong className="font-medium">No business source.</strong> This client has more than one server in service
        (ready or in maintenance) and none is chosen to count its business numbers, so no new numbers are counted.
        Staff who manage servers can choose one on that server's sheet.
      </span>
    </p>
  );
}
