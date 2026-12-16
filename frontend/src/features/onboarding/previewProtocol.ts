import type { BrandJson } from "./buildBrandJson";

/**
 * The platform's brand-preview frame, postMessage protocol v1 (INBOX_PLATFORM "CP → Platform 16 Dec 21:25"):
 *
 * - frame → panel: `ready` (once loaded; again after a reload), then per render `rendered`, or `error` with problems
 *   (the frame keeps its last good picture), and `size` (content height in CSS px);
 * - panel → frame: `render` {seq, brand, assets, theme, page} on every change; `seq` only rises.
 *
 * The frame is sandboxed without allow-same-origin, so it has an opaque origin: the panel posts with targetOrigin "*"
 * and so sends nothing secret (the brand.json the person is typing and the pictures they uploaded).
 */
export const PROTOCOL_VERSION = 1;
export const MAX_ASSET_BYTES = 900_000;
export const MIN_HEIGHT = 240;
export const MAX_HEIGHT = 4000;

export type PreviewPage = "landing" | "student" | "staff";
export type PreviewTheme = "light" | "dark";
export interface PreviewProblem { path: string; message: string }

export type FrameMessage =
  | { kind: "ready" }
  | { kind: "rendered"; seq: number }
  | { kind: "error"; seq: number; problems: PreviewProblem[] }
  | { kind: "size"; seq: number; height: number };

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const isSeq = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value >= 0;

/**
 * What a message event from the frame says, or null to ignore it: only a message whose `source` IS the frame's own
 * window (`frame`), with `v === 1`, a known type and a well-formed body, is believed. Everything else is dropped.
 */
export function readFrameMessage(event: { source: unknown; data: unknown }, frame: Window | null | undefined): FrameMessage | null {
  if (!frame || event.source !== frame) return null;
  const data = event.data;
  if (!isObject(data) || data.v !== PROTOCOL_VERSION) return null;
  switch (data.type) {
    case "khatwa.preview.ready":
      return { kind: "ready" };
    case "khatwa.preview.rendered":
      return isSeq(data.seq) ? { kind: "rendered", seq: data.seq } : null;
    case "khatwa.preview.size":
      return isSeq(data.seq) && typeof data.height === "number" && Number.isFinite(data.height) ? { kind: "size", seq: data.seq, height: data.height } : null;
    case "khatwa.preview.error": {
      if (!isSeq(data.seq) || !Array.isArray(data.problems)) return null;
      const problems = data.problems.filter((item): item is PreviewProblem => isObject(item) && typeof item.path === "string" && typeof item.message === "string")
        .slice(0, 20).map((item) => ({ path: item.path.slice(0, 120), message: item.message.slice(0, 300) }));
      return { kind: "error", seq: data.seq, problems };
    }
    default:
      return null;
  }
}

export function renderMessage(seq: number, brand: BrandJson, assets: Record<string, string>, theme: PreviewTheme, page: PreviewPage) {
  return { type: "khatwa.preview.render", v: PROTOCOL_VERSION, seq, brand, assets, theme, page };
}

/** The frame's own height, kept inside the panel's limits whatever the frame says. */
export function clampHeight(height: number): number {
  return Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, Math.round(height)));
}

/** The brand.json path the frame names ("colors.primary") -> the form field it belongs to. */
export const PROBLEM_FIELDS: Record<string, string> = {
  "name.primary": "name_primary", "name.accent": "name_accent", "colors.primary": "color_primary",
  "colors.secondary": "color_secondary", "colors.accent": "color_accent", "fonts.body": "font_body",
  "fonts.display": "font_display", "fonts.googleFontsHref": "font_body", "meta.lang": "lang", "meta.dir": "lang",
  "assets.logoDark": "logo", "assets.iconmark": "iconmark", "assets.favicon": "favicon",
};

export function fieldOfProblem(path: string): string | null {
  return PROBLEM_FIELDS[path.replace(/^\$\./, "").replace(/\[\d+\]/g, "")] ?? null;
}
