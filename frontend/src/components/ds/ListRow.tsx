import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { Dot, type Status } from "./Dot";
import { Num } from "./Num";
import { Tag } from "./Tag";

/**
 * The core row: a 64 px time column (Geist Mono) | a 7 px status dot | the content (a tag, the title and a meta line) |
 * the actions. Padding 13/16, radius 10; hover and the row in keyboard focus take the indigo tint, with no border between
 * rows. Pass what `useListKeys().rowProps(i)` gives to wire J/K and Enter.
 */
export function ListRow({ time, status, statusLabel, tag, title, meta, actions, selected, onOpen, rowRef, onActivate, className }: {
  time?: ReactNode;
  status: Status;
  /** Names the dot for a screen reader (the colour alone says nothing). */
  statusLabel?: string;
  tag?: ReactNode;
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  selected?: boolean;
  /** Clicking the row (not its actions) opens it. */
  onOpen?: () => void;
  rowRef?: (element: HTMLElement | null) => void;
  onActivate?: () => void;
  className?: string;
}) {
  return (
    <div
      ref={rowRef}
      role="listitem"
      data-selected={selected ? "true" : undefined}
      onClick={onOpen ? () => { onActivate?.(); onOpen(); } : undefined}
      onMouseEnter={onActivate}
      className={cn(
        "grid grid-cols-[64px_14px_minmax(0,1fr)_auto] items-center gap-x-3.5 rounded-lg px-4 py-[13px] transition-colors hover:bg-brand-soft",
        selected && "bg-brand-soft",
        onOpen && "cursor-pointer",
        className,
      )}
    >
      <span className="text-xs text-t3">{time ? <Num>{time}</Num> : null}</span>
      <Dot status={status} label={statusLabel} />
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {tag ? <Tag>{tag}</Tag> : null}
          <span className="truncate text-row font-medium text-t1">{title}</span>
        </div>
        {meta ? <div className="mt-1 truncate text-meta text-t3">{meta}</div> : null}
      </div>
      <div className="flex items-center gap-1.5" onClick={(event) => event.stopPropagation()}>{actions}</div>
    </div>
  );
}

/** The rows of one list section, announced as a list. */
export function ListRows({ children, label, className }: { children: ReactNode; label: string; className?: string }) {
  return <div role="list" aria-label={label} className={cn("flex flex-col", className)}>{children}</div>;
}
