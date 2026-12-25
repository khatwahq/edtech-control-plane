import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";

import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

/**
 * Panel v2 tabs (client hub, detail pages): different pages of one thing. A text row on a hairline; the current tab is
 * semibold ink with a 2 px blue underline, the others muted. `count` is a small mono number after the label.
 */
/** Radix Tabs defaults to left-to-right: the tabs follow the screen's direction, so they start at the right in Arabic. */
export function UnderlineTabs(props: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Root>) {
  const { dir } = useT();
  return <TabsPrimitive.Root dir={dir} {...props} />;
}

export const UnderlineTabsList = React.forwardRef<React.ElementRef<typeof TabsPrimitive.List>, React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>>(
  ({ className, ...props }, ref) => <TabsPrimitive.List ref={ref} className={cn("flex border-b border-line max-[900px]:overflow-x-auto max-[900px]:overflow-y-hidden", className)} {...props} />,
);
UnderlineTabsList.displayName = "UnderlineTabsList";

export const UnderlineTab = React.forwardRef<React.ElementRef<typeof TabsPrimitive.Trigger>, React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger> & { count?: number }>(
  ({ className, children, count, ...props }, ref) => (
    <TabsPrimitive.Trigger ref={ref}
      className={cn("-mb-px me-[22px] inline-flex h-[42px] shrink-0 whitespace-nowrap items-center gap-[7px] border-b-2 border-transparent px-0 text-[13.5px] ar:text-[14px] font-medium text-t3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=active]:border-primary data-[state=active]:font-semibold data-[state=active]:text-t1", className)}
      {...props}>
      {children}
      {count !== undefined && <span dir="ltr" className="font-mono text-[11.5px] font-normal tabular-nums text-t3 [unicode-bidi:isolate]">{count}</span>}
    </TabsPrimitive.Trigger>
  ),
);
UnderlineTab.displayName = "UnderlineTab";

export const UnderlineTabsContent = TabsPrimitive.Content;
