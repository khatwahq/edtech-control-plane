import type { ReactNode } from "react";
import { Lock } from "lucide-react";

import { cn } from "@/lib/utils";

export type BadgeTone = "neutral" | "blue" | "ok" | "warn" | "bad";

/**
 * Panel v2 badge (design system "Controls"): one shape, 20 px tall, radius 5, five tones. A status badge carries a dot and a
 * word (colour is never the only signal); a mono badge is for IDs, versions and fingerprints; a value nobody can edit is
 * shown as a badge, never as a disabled input. `locked` adds the lock icon.
 */
const TONES: Record<BadgeTone, { box: string; dot: string }> = {
  neutral: { box: "border-badge-edge bg-soft text-t2", dot: "bg-neutral-dot" },
  blue: { box: "border-blue-tint-edge bg-blue-tint text-primary-text", dot: "bg-primary" },
  ok: { box: "border-ok-tint bg-ok-tint text-ok-text", dot: "bg-success" },
  warn: { box: "border-warn-tint bg-warn-tint text-warn-text", dot: "bg-warning" },
  bad: { box: "border-bad-tint bg-bad-tint text-bad", dot: "bg-bad" },
};

export function StatusBadge({ tone = "neutral", dot = false, mono = false, locked = false, children, className }: {
  tone?: BadgeTone;
  /** A status dot before the word (healthy, attention, critical, UAT, Live). */
  dot?: boolean;
  /** Geist Mono, left to right: an ID, a version, a fingerprint, a server name. */
  mono?: boolean;
  locked?: boolean;
  children: ReactNode;
  className?: string;
}) {
  const style = TONES[tone];
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-sm border px-[7px] text-chip font-medium",
        style.box,
        mono && "font-mono [direction:ltr] [unicode-bidi:isolate]",
        className,
      )}
    >
      {dot && <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", style.dot)} />}
      {locked && <Lock aria-hidden="true" className="size-3 shrink-0" strokeWidth={2} />}
      {children}
    </span>
  );
}
