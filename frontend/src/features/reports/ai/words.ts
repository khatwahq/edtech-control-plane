import type { FilledText } from "@/pages/designV2/useBoardText";

/** Why the service's numbers are missing; null when it answered. */
export function whyText(why: string | null, fill: FilledText): string | null {
  if (why === null) return null;
  return why === "ai_reviewer_off" ? fill("The panel is not connected to the AI service.") : fill("The AI service could not be reached.");
}

/** Why the totals are not the whole story, in the words of the Khatwa AI page's Money tab (its own Arabic). */
export const INCOMPLETE: Record<string, string> = {
  costs_unavailable: "The AI service does not report costs yet, so cost, profit and margin are not known.",
  no_plan: "A client that used minutes has no subscription recorded, so total profit and margin are not known.",
  server_cost_unknown: "The server's monthly cost is not recorded for every day of this period, so cost, profit and margin are not known.",
  provider_split_unknown: "Some older attempts have a total cost only, not split between Azure and LLM.",
  unlinked_usage: "The totals include usage that is not linked to a client here.",
  undated_request: "An approved pack has no date, so its price may be missing.",
};

/** The board's questions that no platform reports yet. */
export const UNKNOWN: Record<string, string> = {
  exam_scores_with_and_without: "Do the students who use it do better in exams?",
  score_distribution: "How are the students' scores spread?",
  recordings_per_student: "Do the students come back to it?",
};
