import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

// The Deal CRM's LeadProfile tabs (pages/leads/LeadProfile.tsx): underlined, not the panel's filled pills. Shared by
// the panel's detail pages that copy it (a lead, a client's finance page).
export const DETAIL_TAB_LIST = "w-full flex justify-start space-x-5 bg-transparent border-none text-ui-ink-soft bg-none p-0 relative after:absolute after:content-[''] after:w-full after:h-[1px] after:bg-ui-line-strong after:-bottom-1 after:rounded-md rounded-none";
export const DETAIL_TAB = "h-auto rounded-none data-[state=active]:bg-transparent data-[state=active]:shadow-none data-[state=active]:text-primary data-[state=active]:font-medium data-[state=active]:relative data-[state=active]:after:absolute data-[state=active]:after:content-[''] data-[state=active]:after:w-full data-[state=active]:after:h-[2px] data-[state=active]:after:-bottom-1 data-[state=active]:after:bg-primary px-0 py-1 font-normal inline-flex items-center";

/** One fact of the details grid (the Deal CRM's DetailItem): a grey icon tile, the label, the value. */
export function DetailItem({ icon: Icon, label, children }: { icon: LucideIcon; label: string; children: ReactNode }) {
  return (
    <li className="flex items-center space-x-2 flex-wrap gap-y-1">
      <span className="flex items-center space-x-[6px] text-ui-ink-muted">
        <span className="p-2 bg-ui-sunken rounded-lg"><Icon className="h-4 w-4" aria-hidden="true" /></span>
        <span>{label}:</span>
      </span>
      <span className="font-medium whitespace-pre-line text-ui-ink">{children}</span>
    </li>
  );
}
