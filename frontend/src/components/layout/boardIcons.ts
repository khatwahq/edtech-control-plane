import { createLucideIcon } from "lucide-react";

/** The Leads and Deployments icons exactly as the Shell design board draws them (the stock lucide ones differ in a few strokes). */
export const LeadsIcon = createLucideIcon("leads", [
  ["circle", { cx: "12", cy: "12", r: "8", key: "a" }],
  ["circle", { cx: "12", cy: "12", r: "3", key: "b" }],
]);
export const DeploymentsIcon = createLucideIcon("deployments", [["path", { d: "M5 19l3-1 8-8a3 3 0 0 0-4-4L4 14l-1 3z", key: "a" }]]);

// the Finance Expenses board's own 24-grid marks (category pills, "Reversed", "Repeats"): the board draws these, not Lucide's
export const SparkleIcon = createLucideIcon("sparkle", [["path", { d: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z", key: "a" }], ["path", { d: "M19 17v4M17 19h4", key: "b" }]]);
export const PlayIcon = createLucideIcon("play-solid", [["path", { d: "M7 4.5v15l12-7.5z", key: "a" }]]);
export const CloudIcon = createLucideIcon("cloud-board", [["path", { d: "M7 18a4 4 0 0 1-.6-7.96A5.5 5.5 0 0 1 17 9.5a4.2 4.2 0 0 1 .5 8.5z", key: "a" }]]);
export const RepeatBoardIcon = createLucideIcon("repeat-board", [["path", { d: "M20 11a8 8 0 1 0-2.3 5.7", key: "a" }], ["path", { d: "M20 4v7h-7", key: "b" }]]);
export const UndoBoardIcon = createLucideIcon("undo-board", [["path", { d: "M9 14L4 9l5-5", key: "a" }], ["path", { d: "M4 9h10a6 6 0 0 1 0 12h-3", key: "b" }]]);
export const FileBoardIcon = createLucideIcon("file-board", [["path", { d: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z", key: "a" }], ["path", { d: "M14 3v5h5", key: "b" }]]);
export const GlobeBoardIcon = createLucideIcon("globe-board", [["circle", { cx: "12", cy: "12", r: "9", key: "a" }], ["path", { d: "M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18", key: "b" }]]);
export const ServerBoardIcon = createLucideIcon("server-board", [["rect", { x: "3", y: "4", width: "18", height: "7", rx: "2", key: "a" }], ["rect", { x: "3", y: "13", width: "18", height: "7", rx: "2", key: "b" }], ["path", { d: "M7 7.5h.01M7 16.5h.01", key: "c" }]]);
export const ReportsIcon = createLucideIcon("reports", [["path", { d: "M4 4v16h16", key: "a" }], ["path", { d: "M8 16v-4M12.5 16V8M17 16v-6", key: "b" }]]);
export const ExportBoardIcon = createLucideIcon("export-board", [["path", { d: "M12 4v11M7 11l5 5 5-5M4 20h16", key: "a" }]]);
