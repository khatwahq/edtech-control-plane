import { createLucideIcon } from "lucide-react";

/** The Leads and Deployments icons exactly as the Shell design board draws them (the stock lucide ones differ in a few strokes). */
export const LeadsIcon = createLucideIcon("leads", [
  ["circle", { cx: "12", cy: "12", r: "8", key: "a" }],
  ["circle", { cx: "12", cy: "12", r: "3", key: "b" }],
]);
export const DeploymentsIcon = createLucideIcon("deployments", [["path", { d: "M5 19l3-1 8-8a3 3 0 0 0-4-4L4 14l-1 3z", key: "a" }]]);
export const SparkleIcon = createLucideIcon("sparkle", [["path", { d: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z", key: "a" }], ["path", { d: "M19 17v4M17 19h4", key: "b" }]]);
