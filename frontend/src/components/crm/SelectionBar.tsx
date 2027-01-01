import type { ReactNode } from "react";
import { X } from "lucide-react";

import { useBoardText } from "@/pages/designV2/useBoardText";

import { Button } from "../ui/button";

/**
 * The CRM's bulk action bar (components/leads/ActionBar.tsx): a dark floating bar; on the left one chip that says how
 * many rows are selected and clears them, on the right the actions (ghost buttons with an icon). No export action.
 */
export function SelectionBar({ count, noun, onClear, children }: {
  count: number;
  /** Singular and plural of what is selected, e.g. ["client", "clients"]. */
  noun: [string, string];
  onClear: () => void;
  children: ReactNode;
}) {
  const tx = useBoardText();
  if (!count) return null;
  const label = `${count} ${count === 1 ? noun[0] : noun[1]} selected`;
  return (
    <div role="region" aria-label={tx("Selected rows")}
      className="fixed bottom-10 left-1/2 transform -translate-x-1/2 z-30 bg-selection-bar text-white text-sm border border-primary/20 px-2 py-2 rounded-xl w-[85%] shadow-lg shadow-primary/10 backdrop-blur-sm transition-all duration-300 ease-in-out opacity-0 translate-y-4 data-[visible=true]:opacity-100 data-[visible=true]:translate-y-0 "
      data-visible={count > 0}>
      <div className="flex justify-between items-center">
        <div className="flex items-center space-x-2">
          <Button onClick={onClear} variant="outline" aria-label={tx("Clear the selection ({name})").replace("{name}", label)}
            className="bg-transparent text-white border-white/20 hover:bg-white space-x-2">
            <span>{label}</span>
            <X className="w-4 h-4" aria-hidden="true" />
          </Button>
        </div>
        <div className="flex items-center space-x-1">{children}</div>
      </div>
    </div>
  );
}
