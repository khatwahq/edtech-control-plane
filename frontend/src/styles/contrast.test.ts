import { readFrontendFile, readSources } from "@/test/files";

import { contrast } from "./contrast";

const css = readFrontendFile("src/index.css");

/**
 * The brand tokens are the colours declared in index.css. Every pair below is a foreground/background combination
 * the UI uses; the test fails the build if one drops under its WCAG 2.2 AA threshold. A colour token that is in no
 * pair and not in EXEMPT also fails, so a new colour cannot slip in unchecked. docs/BRAND.md lists the results.
 */
const MIN = { text: 4.5, largeText: 3, ui: 3 } as const;
type Kind = keyof typeof MIN;

const PAIRS: [fg: string, bg: string, kind: Kind, use: string][] = [
  ["foreground", "background", "text", "CRM body"],
  ["card-foreground", "card", "text", "card content"],
  ["popover-foreground", "popover", "text", "menu and popover text"],
  ["primary-foreground", "primary", "text", "default button"],
  ["primary-foreground", "primary-strong", "text", "default button and badge, hover; active status pill count"],
  ["secondary-foreground", "secondary", "text", "secondary button"],
  ["muted-foreground", "muted", "text", "muted surface"],
  ["muted-foreground", "background", "text", "table headings and descriptions"],
  ["accent-foreground", "accent", "text", "highlighted menu items"],
  ["destructive-foreground", "destructive", "text", "destructive actions"],
  ["destructive-foreground", "destructive-badge-hover", "text", "destructive badge, hover"],
  ["primary", "background", "text", "links and selected navigation text"],
  ["primary", "brand-soft", "text", "active sidebar item"],
  ["ink", "background", "text", "dark text and headings"],
  ["ink", "brand-soft", "text", "text on the soft surface, menu hover"],
  ["foreground", "tabs-surface", "text", "inactive tab"],
  ["black", "badge-gold", "text", "gold badge"],
  ["white", "badge-silver", "text", "silver badge"],
  ["white", "selection-bar", "text", "selected-rows bar"],
  ["gray-800", "yellow_card_soft", "text", "Overview card text"],
  ["gray-800", "red_card_soft", "text", "Overview card text"],
  ["gray-800", "green_card_soft", "text", "Overview card text"],
  ["gray-700", "yellow_card_soft", "text", "Overview card detail"],
  ["gray-700", "red_card_soft", "text", "Overview card detail"],
  ["gray-700", "green_card_soft", "text", "Overview card detail"],
  ["ring", "background", "ui", "keyboard focus"],
  ["primaryColor", "background", "ui", "select focus"],
  ["input", "background", "ui", "control boundaries"],
  // The CRM palette colours the pages use for text (styles/contrast.test.ts lists every one in use).
  ["gray-900", "white", "text", "headings and body on cards"],
  ["gray-800", "white", "text", "strong text"],
  ["gray-700", "white", "text", "secondary text"],
  ["gray-600", "white", "text", "descriptions"],
  ["gray-500", "white", "text", "helper text, timestamps, table sub-lines"],
  ["gray-500", "gray-50", "text", "helper text on the soft surface"],
  ["gray-600", "gray-50", "text", "descriptions on the soft surface"],
  ["red-600", "white", "text", "errors and destructive links"],
  ["red-700", "red-50", "text", "form error"],
  ["green-700", "green-50", "text", "success notice"],
  ["amber-800", "amber-50", "text", "warning and Dangerous badge"],
  ["blue-700", "blue-50", "text", "info notice"],
  ["blue-600", "white", "text", "edit icon and links"],
  ["emerald-600", "emerald-50", "text", "CRM activity card label (following)"],
  ["orange-600", "orange-50", "text", "CRM activity card label (no answer)"],
  // Alert severity (BRAND.md, "Severity"): the badge text on its own fill, the fill or edge against the page, and the
  // fills against ink, the stand-in for a future dark surface (dark mode is its own later PR).
  ["severity-critical-foreground", "severity-critical", "text", "critical badge"],
  ["severity-warning-foreground", "severity-warning", "text", "warning badge"],
  ["severity-critical", "background", "ui", "critical badge edge on the page"],
  ["severity-warning-edge", "background", "ui", "warning badge edge on the page"],
  ["severity-critical", "ink", "ui", "critical badge on a dark surface"],
  ["severity-warning", "ink", "ui", "warning badge on a dark surface"],
];

/**
 * CRM values under the WCAG 2.2 AA minimum, kept because the panel copies the CRM design system and accepted by Moataz
 * (DECISIONS.md 24; BRAND.md lists them as C1 to C4). Each pin is the CRM's own ratio, so a further drop still fails.
 */
const CRM_PINNED: Record<string, { ratio: number; decision: string }> = {
  "muted-foreground on muted": { ratio: 4.34, decision: "BRAND.md pin C1 (CRM muted text)" },
  "destructive-foreground on destructive": { ratio: 3.6, decision: "BRAND.md pin C2 (CRM red)" },
  "destructive-foreground on destructive-badge-hover": { ratio: 2.87, decision: "BRAND.md pin C2 (CRM red)" },
  "input on background": { ratio: 1.25, decision: "BRAND.md pin C3 (CRM input border)" },
  "emerald-600 on emerald-50": { ratio: 3.57, decision: "BRAND.md pin C4 (CRM activity card colours)" },
};

/** Colours that are deliberately not a text or control colour. */
const EXEMPT: Record<string, string> = {
  border: "dividers and card edges",
  yellow_card: "decorative CRM card colour",
  red_card: "decorative CRM card colour",
  green_card: "decorative CRM card colour",
  "brand-light": "the Khatwa light accent: chart series and the banner gradient, never text or a control edge",
  ...Object.fromEntries([1, 2, 3, 4, 5].map((n) => [`chart-${n}`, "chart graphics with separate text labels"])),
};

function hex(channels: number[]) {
  return "#" + channels.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
}

function hslToHex(triplet: string) {
  const match = /^(\d+(?:\.\d+)?) (\d+(?:\.\d+)?)% (\d+(?:\.\d+)?)%$/.exec(triplet);
  if (!match) throw new Error(`Unrecognized HSL triplet: ${triplet}`);
  const [hue, saturation, lightness] = match.slice(1).map(Number) as [number, number, number];
  const l = lightness / 100;
  const a = saturation / 100 * Math.min(l, 1 - l);
  return hex([0, 8, 4].map((n) => {
    const k = (n + hue / 30) % 12;
    return 255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)));
  }));
}

function onWhite(colour: string, opacity: number) {
  return hex([1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16) * opacity + 255 * (1 - opacity)));
}

function declaredColours(): Record<string, string> {
  const root = Object.fromEntries([...css.matchAll(/^ {4}--([\w-]+): ([^;]+);/gm)].map(([, name, value]) => [name!, value!]));
  const declarations = Object.fromEntries([...css.matchAll(/^ {2}--color-([\w-]+): ([^;]+);/gm)].map(([, name, value]) => [name!, value!]));
  function resolve(name: string): string {
    const value = declarations[name] ?? "";
    if (/^#[\da-f]{6}$/i.test(value)) return value.toLowerCase();
    if (/^#[\da-f]{3}$/i.test(value)) return `#${[...value.slice(1)].map((c) => c + c).join("")}`.toLowerCase();
    const hsl = /^hsl\(var\(--([\w-]+)\)\)$/.exec(value);
    if (hsl) return hslToHex(root[hsl[1]!]!);
    const alias = /^var\(--color-([\w-]+)\)$/.exec(value);
    if (alias) return resolve(alias[1]!);
    throw new Error(`Unclassified colour expression for ${name}: ${value}`);
  }
  return {
    ...Object.fromEntries(Object.keys(declarations).map((name) => [name, resolve(name)])),
    "destructive-badge-hover": onWhite(resolve("destructive"), 0.8),
  };
}

describe("brand colour tokens", () => {
  const colours = declaredColours();

  it("are read from index.css", () => {
    expect(Object.keys(colours).length).toBeGreaterThan(15);
  });

  it.each(PAIRS)("%s on %s (%s) meets its minimum", (fg, bg, kind, use) => {
    const fgValue = colours[fg];
    const bgValue = colours[bg];
    expect(fgValue, `unknown token ${fg}`).toBeDefined();
    expect(bgValue, `unknown token ${bg}`).toBeDefined();
    const ratio = contrast(fgValue!, bgValue!);
    const pinned = CRM_PINNED[`${fg} on ${bg}`];
    const minimum = pinned ? pinned.ratio : MIN[kind];
    expect(ratio, `${fg} on ${bg} (${use}) is ${ratio.toFixed(2)}:1, needs ${minimum}:1`).toBeGreaterThanOrEqual(minimum);
  });

  it("pins only CRM values that are actually under the minimum", () => {
    for (const [pair, { ratio }] of Object.entries(CRM_PINNED)) {
      const [fg, bg] = pair.split(" on ") as [string, string];
      const kind = PAIRS.find(([f, b]) => f === fg && b === bg)?.[2];
      expect(kind, `${pair} is pinned but not a pair`).toBeDefined();
      expect(ratio).toBeLessThan(MIN[kind!]);
      const actual = contrast(colours[fg]!, colours[bg]!);
      expect(actual).toBeGreaterThanOrEqual(ratio);
      expect(actual - ratio, `${pair}: pin it at its current ratio`).toBeLessThan(0.01);
    }
  });

  it("classifies every colour token", () => {
    const used = new Set(PAIRS.flatMap(([fg, bg]) => [fg, bg]));
    // The CRM's Tailwind palette (gray-500, red-600, …) is checked through the pairs above for every shade used as text.
    const palette = (name: string) => /^[a-z]+-\d{2,3}$/.test(name) || name === "white" || name === "black";
    const unclassified = Object.keys(colours).filter((name) => !used.has(name) && !(name in EXEMPT) && !palette(name));
    expect(unclassified, "add a contrast pair for it, or list it in EXEMPT with a reason").toEqual([]);
  });

  it("keeps the exempt colours out of every pair", () => {
    const used = new Set(PAIRS.flatMap(([fg, bg]) => [fg, bg]));
    for (const name of Object.keys(EXEMPT)) expect(used.has(name), `${name} is exempt, so it may not carry text or a boundary`).toBe(false);
  });

  it("keeps the documented anchors", () => {
    // The Khatwa logo palette (DECISIONS.md), in place of the CRM's purple; everything else is the CRM's.
    expect(colours["primary"]).toBe("#4f46e5");
    expect(colours["ink"]).toBe("#111827");
    expect(colours["foreground"]).toBe("#111827");
    expect(colours["brand-light"]).toBe("#a5b4fc");
    expect(colours["brand-soft"]).toBe("#f5f5ff");
    expect(colours["ring"]).toBe("#4f46e5");
    expect(colours["muted"]).toBe("#f5f5f5");
    expect(colours["gray-500"]).toBe("#6b7280"); // the CRM's Tailwind 3 value, not Tailwind 4's OKLCH one
    expect(colours["primaryColor"]).toBe("#111827");
  });
});

describe("exempt colours are never used as text or as a control boundary", () => {
  const sources = Object.fromEntries(readSources([".ts", ".tsx"]));
  const offenders = new RegExp(`\\b(?:text|placeholder|caret|fill|stroke|accent|border-input|ring|outline)-(?:${Object.keys(EXEMPT).join("|")})\\b`);

  it("scans the sources", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20);
  });

  it("finds no decorative colours used for text or control boundaries", () => {
    const hits = Object.entries(sources)
      .filter(([file]) => !file.endsWith(".test.ts") && !file.endsWith(".test.tsx"))
      .filter(([, text]) => offenders.test(text))
      .map(([file]) => file);
    expect(hits).toEqual([]);
  });
});
