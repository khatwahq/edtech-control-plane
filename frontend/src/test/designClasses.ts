/**
 * The guard on class names (designClasses.test.ts): the panel's colours are the design tokens (`text-t2`, `bg-soft`,
 * `text-bad`…), never Tailwind's palette, white, black, a hex value or shadcn's own names, and every side is logical
 * (`ms`, `pe`, `start`, `text-end`), so Arabic mirrors.
 *
 * A line that truly needs one says why, in at least three words, on that same line; the marker covers no other line:
 *   "left-0", // design-guard: allow <the reason, three words or more>
 */
const COLOUR = "(?:text|bg|border(?:-[trblxyse])?|ring(?:-offset)?|fill|stroke|divide|from|to|via|outline|placeholder|decoration|shadow|caret|accent)";
const FAULTS = [
  // Tailwind's palette
  `${COLOUR}-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\\d{2,3}`,
  // white, black and shadcn's own greys (a longer token such as text-primary-foreground is not one of them)
  `${COLOUR}-(?:white|black|muted|muted-foreground|foreground)(?![\\w-])`,
  // a hex colour written in the class
  `[a-z][a-z-]*-\\[[^\\]\\s"'\`]*#[0-9a-fA-F]{3,8}[^\\]\\s"'\`]*\\]`,
  // left and right
  `-?(?:ml|mr|pl|pr|scroll-ml|scroll-mr|scroll-pl|scroll-pr|left|right|border-l|border-r|rounded-(?:l|r|tl|tr|bl|br))-(?:\\d|\\[|px|auto|full|xs|sm|md|lg|xl|none)[^\\s"'\`};]*`,
  "(?:text-(?:left|right)|float-(?:left|right)|clear-(?:left|right)|border-[lr]|rounded-(?:l|r|tl|tr|bl|br))(?![\\w-])",
].map((pattern) => new RegExp(`(?<![\\w-])${pattern}`, "g"));
const ALLOWED = /design-guard: allow(?:\s+[^\s*/}]+){3,}/;

/** The classes at fault in one source file, as [line number, class], leaving out the lines that give a reason. */
export function designFaults(source: string, css = false): [number, string][] {
  return source.split("\n").flatMap((line, index) => {
    if (ALLOWED.test(line) || (css && !line.includes("@apply"))) return [];
    return FAULTS.flatMap((fault) => [...line.matchAll(fault)].map((match): [number, string] => [index + 1, match[0]]));
  });
}

/** How many times each class at fault is in a file: one gone never makes room for another. */
export function countFaults(source: string, css = false): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const [, name] of designFaults(source, css)) counts[name] = (counts[name] ?? 0) + 1;
  return counts;
}
