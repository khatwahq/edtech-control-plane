/**
 * Sheet: a side panel (adapted from the reference CRM's shadcn sheet). Built on our one dialog library (dialog.tsx, Radix
 * Dialog) so focus trapping, scroll lock (nonce'd style) and Escape behave like every other dialog of the panel.
 */
import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

import { DialogContent } from "./dialog";

export { Dialog as Sheet, DialogDescription as SheetDescription, DialogTitle as SheetTitle } from "./dialog";

export function SheetContent({ className, ...props }: Omit<ComponentProps<typeof DialogContent>, "variant">) {
  return <DialogContent variant="sheet" className={cn("max-w-2xl p-0", className)} {...props} />;
}
