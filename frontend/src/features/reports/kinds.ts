import type { LineFill } from "./kit/tones";
import type { IncomeKind } from "./reportsApi";

/** What money came in for: its name and its colour, the same on every report. */
export const KIND: Record<IncomeKind, { label: string; fill: LineFill }> = {
  upfront: { label: "Lifetime licence", fill: "blue" }, revenue_share: { label: "Support share", fill: "blue2" }, khatwa_ai: { label: "Khatwa AI", fill: "blue3" },
  vstream: { label: "VStream", fill: "ink" }, other: { label: "Other", fill: "grey" }, untagged: { label: "No purpose written", fill: "pale" },
};
