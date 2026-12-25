/**
 * The guard on class names (designClasses.test.ts): the panel's colours are the design tokens (`text-t2`, `bg-soft`,
 * `text-bad`…), never Tailwind's palette, and every side is logical (`ms`, `pe`, `start`, `text-end`), so Arabic mirrors.
 *
 * A line that truly needs one says why on the line above it, or on the line itself:
 *   // design-guard: allow <reason>
 */
const PALETTE = /(?<![\w-])(?:text|bg|border(?:-[trblxyse])?|ring|fill|stroke|divide|from|to|via|outline|placeholder|decoration)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}/g;
const PHYSICAL = /(?<![\w-])-?(?:(?:ml|mr|pl|pr|scroll-ml|scroll-mr|left|right|border-l|border-r|rounded-(?:l|r|tl|tr|bl|br))-(?:\d|\[|px|auto|full|sm|md|lg|xl)|(?:text-(?:left|right)|border-[lr]|rounded-(?:l|r|tl|tr|bl|br))(?![\w-]))/g;
const ALLOWED = /design-guard: allow \S+/;

/** The palette colours and the left/right classes of one source file, leaving out the lines that give a reason. */
export function designFaults(source: string): string[] {
  const lines = source.split("\n");
  return lines.flatMap((line, index) => {
    if (ALLOWED.test(line) || ALLOWED.test(lines[index - 1] ?? "")) return [];
    return [...line.matchAll(PALETTE), ...line.matchAll(PHYSICAL)].map((match) => `${index + 1}: ${match[0]}`);
  });
}
