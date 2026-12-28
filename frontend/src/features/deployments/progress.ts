import type { Language } from "@/i18n/core";

import type { Deployment } from "./deploymentsApi";

export interface PlainStep {
  id: "copy" | "ready" | "update" | "check";
  status: "done" | "now" | "later";
}

/** How many of the four plain steps are behind us once deploy.sh reports this one of its own as ended well. */
const BEHIND: Record<string, number> = { backup: 1, features_gate: 2, migrate: 2, switch: 3, update_images: 3, unchanged: 3, verify: 3 };

/**
 * deploy.sh's many steps as the four of Screen 25. A step counts as done only from a line the server reported as ok,
 * and the last one only once the panel itself verified it. No safety copy is claimed where none is taken: a first deploy
 * has no data yet, and deploy.sh may say it skipped it.
 */
export function plainSteps(row: Deployment): PlainStep[] {
  const run = (row.steps ?? []).filter((step) => step.phase === "run");
  const reached = row.state === "verifying" ? 3 : Math.max(0, ...run.filter((step) => step.status === "ok" || step.status === "warning").map((step) => BEHIND[step.step] ?? 0));
  const noCopy = row.kind === "first" || !run.some((step) => step.step === "backup" && step.status !== "skipped") && (reached > 0 || run.some((step) => step.step === "backup"));
  const all: PlainStep["id"][] = ["copy", "ready", "update", "check"];
  return all.map((id, index): PlainStep => ({ id, status: index < reached ? "done" : row.state !== "queued" && index === reached ? "now" : "later" }))
    .filter((step) => !(noCopy && step.id === "copy"))
    .map((step, index, list) => (index === 0 && step.status === "later" && row.state === "running" && !list.some((one) => one.status === "now") ? { ...step, status: "now" } : step));
}

const count = (n: number, one: string, two: string, few: string) => (n === 1 ? one : n === 2 ? two : n <= 10 ? `${n} ${few}` : `${n} ${one}`);

/** How long the run took: "1 min 42 s", «دقيقة و42 ثانية». Empty when it is not known. */
export function tookText(row: Pick<Deployment, "started_at" | "finished_at">, language: Language): string {
  if (!row.started_at || !row.finished_at) return "";
  const total = Math.round((new Date(row.finished_at).getTime() - new Date(row.started_at).getTime()) / 1000);
  if (!(total > 0)) return "";
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  if (language === "en") return [minutes && `${minutes} min`, seconds && `${seconds} s`].filter(Boolean).join(" ");
  return [minutes && count(minutes, "دقيقة", "دقيقتين", "دقايق"), seconds && count(seconds, "ثانية", "ثانيتين", "ثواني")].filter(Boolean).join(" و");
}
