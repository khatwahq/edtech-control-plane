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

/** Scrolls the row sideways, never the page, just enough to show the whole current tab. */
function reveal(row: HTMLElement | null) {
  const current = row?.querySelector("[data-state=active]");
  if (!row || !current) return;
  const [frame, tab] = [row.getBoundingClientRect(), current.getBoundingClientRect()];
  if (tab.left < frame.left) row.scrollLeft += Math.floor(tab.left - frame.left);
  else if (tab.right > frame.right) row.scrollLeft += Math.ceil(tab.right - frame.right);
}

export const UnderlineTabsList = React.forwardRef<React.ElementRef<typeof TabsPrimitive.List>, React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>>(
  ({ className, ...props }, ref) => {
    // more tabs than the screen is wide scroll sideways in their own row; the current one is brought into view
    const list = React.useRef<HTMLDivElement | null>(null);
    React.useImperativeHandle(ref, () => list.current!);
    const shown = React.useRef<Element | null>(null);
    React.useEffect(() => {
      const current = list.current?.querySelector("[data-state=active]") ?? null;
      if (current !== shown.current) reveal(list.current);
      shown.current = current;
    });
    // a count that arrives late, or the font, widens the row and moves the current tab: bring it back
    const tabs = React.Children.toArray(props.children).length;
    React.useEffect(() => {
      const row = list.current;
      if (!row) return;
      const observer = new ResizeObserver(() => reveal(row));
      for (const element of [row, ...row.children]) observer.observe(element);
      return () => observer.disconnect();
    }, [tabs]);
    // the hairline is a shadow, not a border: a border would be cut off under the current tab's underline
    return <TabsPrimitive.List ref={list} className={cn("flex overflow-x-auto shadow-[inset_0_-1px_0_var(--color-line)] [scrollbar-width:none]", className)} {...props} />;
  },
);
UnderlineTabsList.displayName = "UnderlineTabsList";

export const UnderlineTab = React.forwardRef<React.ElementRef<typeof TabsPrimitive.Trigger>, React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger> & { count?: number }>(
  ({ className, children, count, ...props }, ref) => (
    <TabsPrimitive.Trigger ref={ref}
      className={cn("me-[22px] inline-flex shrink-0 whitespace-nowrap h-[42px] items-center gap-[7px] border-b-2 border-transparent px-0 text-[13.5px] ar:text-[14px] font-medium text-t3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring data-[state=active]:border-primary data-[state=active]:font-semibold data-[state=active]:text-t1", className)}
      {...props}>
      {children}
      {count !== undefined && <span dir="ltr" className="font-mono text-[11.5px] font-normal tabular-nums text-t3 [unicode-bidi:isolate]">{count}</span>}
    </TabsPrimitive.Trigger>
  ),
);
UnderlineTab.displayName = "UnderlineTab";

export const UnderlineTabsContent = TabsPrimitive.Content;
