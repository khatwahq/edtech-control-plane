import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/**
 * tailwind-merge, told about the v3 type scale and shadow (index.css): without it `text-chip` and `text-t2` look like two
 * colours and one of them is dropped.
 */
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [{ text: ["eyebrow", "title", "lead", "section", "row", "meta", "kpi", "chip", "nav", "btn", "kbd"] }],
      tracking: [{ tracking: ["eyebrow", "title", "kpi"] }],
      shadow: [{ shadow: ["float"] }],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
