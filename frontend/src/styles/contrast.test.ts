import { readFrontendFile, readSources } from "@/test/files";

import { contrast } from "./contrast";

const fullCss = readFrontendFile("src/index.css");
// The light theme is everything before the dark block (the same token names with dark values, DS_V3_SPEC.md "Dark mode").
const [css = "", darkCss = ""] = fullCss.split("/* DARK-THEME-OVERRIDES");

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
  ["primary-foreground", "primary-strong", "text", "blue fills under white text: default badge, selected tab and day; active status pill count"],
  ["secondary-foreground", "secondary", "text", "secondary button"],
  ["muted-foreground", "muted", "text", "muted surface"],
  ["muted-foreground", "background", "text", "table headings and descriptions"],
  ["accent-foreground", "accent", "text", "highlighted menu items"],
  ["destructive-foreground", "destructive", "text", "destructive actions"],
  ["destructive-foreground", "destructive-badge-hover", "text", "destructive badge, hover"],
  // Electric Blue #1476EF is 4.31:1 on white and 3.95:1 on Paper: under AA for text, so text uses the strong shade (primary-text).
  ["primary-text", "background", "text", "links and selected navigation text"],
  ["primary-text", "canvas", "text", "links on Paper"],
  ["primary-text", "brand-soft", "text", "active sidebar item"],
  ["primary", "background", "ui", "focus ring, progress bars, dots, selection edge on white"],
  ["primary", "canvas", "ui", "the same on Paper"],
  ["white", "carbon", "text", "the sign-in panel"],
  ["ink", "background", "text", "dark text and headings"],
  ["ink", "canvas", "text", "dark text on Paper"],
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
  // Design System v3 (DS_V3_SPEC.md): the neutral text scale, the shell and the core components. t4 is decoration, never text.
  ["t1", "surface", "text", "titles and row titles"],
  ["t2", "surface", "text", "secondary text"],
  ["t3", "surface", "text", "meta, eyebrow, lead, KPI label"],
  ["t2", "soft", "text", "kind tag"],
  ["t3", "kbd-surface", "text", "key hint"],
  ["t3-canvas", "canvas", "text", "sidebar group labels and counts"],
  ["t3-canvas", "nav-active", "text", "search pill"],
  ["t2", "canvas", "text", "sidebar entry"],
  ["t1", "nav-active", "text", "current sidebar entry"],
  ["action-foreground", "action", "text", "primary button"],
  ["action-foreground", "action-hover", "text", "primary button, hover"],
  ["danger", "surface", "text", "overdue and error text"],
  ["positive", "surface", "text", "KPI subline in green"],
  ["avatar-foreground", "avatar", "text", "avatar initials"],
  ["gray-900", "white", "text", "headings and body on cards"],
  ["gray-800", "white", "text", "strong text"],
  ["gray-700", "white", "text", "secondary text"],
  ["gray-600", "white", "text", "descriptions"],
  ["gray-500", "white", "text", "helper text, timestamps, table sub-lines"],
  ["gray-500", "gray-50", "text", "helper text on the soft surface"],
  ["gray-600", "gray-50", "text", "descriptions on the soft surface"],
  // Panel v2 status family (design export 22 Dec): badge text on its tint, the one red, and the blue tint.
  ["ok-text", "ok-tint", "text", "healthy / live badge"],
  ["warn-text", "warn-tint", "text", "attention badge"],
  ["bad", "bad-tint", "text", "critical badge"],
  ["primary-text", "blue-tint", "text", "UAT badge, selected row"],
  ["bad", "surface", "text", "field error text, danger button"],
  ["bad-fill-foreground", "bad-fill", "text", "danger confirm: the only red fill"],
  ["t3", "soft", "text", "muted text on the hover and track fill"],
  ["t3", "canvas", "text", "muted text on Paper"],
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
  "muted-foreground on muted": { ratio: 4.38, decision: "BRAND.md pin C1 (muted text on the soft fill; t3 on #F4F4F2 in DS v3)" },
  "destructive-foreground on destructive": { ratio: 3.6, decision: "BRAND.md pin C2 (CRM red)" },
  "destructive-foreground on destructive-badge-hover": { ratio: 2.87, decision: "BRAND.md pin C2 (CRM red)" },
  "input on background": { ratio: 1.25, decision: "BRAND.md pin C3 (input border, #E6E6E3 in DS v3)" },
  "emerald-600 on emerald-50": { ratio: 3.57, decision: "BRAND.md pin C4 (CRM activity card colours)" },
};

/** Colours that are deliberately not a text or control colour. */
const EXEMPT: Record<string, string> = {
  border: "dividers and card edges",
  yellow_card: "decorative CRM card colour",
  red_card: "decorative CRM card colour",
  green_card: "decorative CRM card colour",
  "brand-light": "the Khatwa light accent: chart series, never text or a control edge",
  line: "DS v3 dividers, the design's hair (#ECEEF2)",
  "line-panel": "DS v3 panel, toast and field border, the design's border (#E1E4EA)",
  "badge-edge": "the neutral badge edge, decoration",
  "blue-tint-edge": "the UAT badge edge, decoration",
  raised: "a lifted surface (popover, toast): an edge-and-shadow fill, never a text background of its own",
  bar: "the neutral chart bar, a chart mark with its number written beside it",
  warning: "DS v3 status dot and square only; the words use another colour",
  success: "DS v3 status dot and square only; green text is `positive`",
  "neutral-dot": "DS v3 neutral status dot and square",
  track: "the switch's off track, a graphic that always sits beside its label",
  t4: "DS v3 decoration (#A1A1AA): never text that must be read",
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

/** A colour with an alpha, laid over the panel it sits on (the dark theme's tints are written as rgb(r g b / a)). */
function composite(r: number, g: number, b: number, alpha: number, over: string) {
  return hex([r, g, b].map((v, i) => v * alpha + parseInt(over.slice(1 + 2 * i, 3 + 2 * i), 16) * (1 - alpha)));
}

function declaredColours(light: string, dark = "", panel = "#ffffff"): Record<string, string> {
  // the light blocks first; the dark block's names, later, replace them (and the hsl triplets of the shadcn tokens, two spaces in)
  const root = Object.fromEntries([
    ...light.matchAll(/^ {4}--([\w-]+): ([^;]+);/gm),
    ...dark.matchAll(/^ {2}--(?!color-)([\w-]+): ([^;]+);/gm),
  ].map(([, name, value]) => [name!, value!]));
  const declarations = Object.fromEntries([...light.matchAll(/^ {2}--color-([\w-]+): ([^;]+);/gm), ...dark.matchAll(/^ {2}--color-([\w-]+): ([^;]+);/gm)]
    .map(([, name, value]) => [name!, value!]));
  function resolve(name: string): string {
    const value = declarations[name] ?? "";
    const rgba = /^rgb\((\d+) (\d+) (\d+) \/ ([\d.]+)\)$/.exec(value);
    if (rgba) return composite(Number(rgba[1]), Number(rgba[2]), Number(rgba[3]), Number(rgba[4]), panel);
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
  const colours = declaredColours(css);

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
    expect(colours["primary"]).toBe("#1476ef"); // Electric Blue (brand-v1)
    expect(colours["primary-strong"]).toBe("#1164cb");
    expect(colours["primary-text"]).toBe("#0b5fd0"); // accentText, 5.8:1 on white (design export 22 Dec)
    expect(colours["ink"]).toBe("#101217"); // Carbon
    expect(colours["carbon"]).toBe("#101217");
    expect(colours["foreground"]).toBe("#101217");
    expect(colours["brand-light"]).toBe("#95c1f8");
    expect(colours["brand-soft"]).toBe("#f1f7fe");
    expect(colours["ring"]).toBe("#1476ef");
    expect(colours["muted"]).toBe("#f4f4f2");
    expect(colours["gray-500"]).toBe("#6b7280"); // the CRM's Tailwind 3 value, not Tailwind 4's OKLCH one
    expect(colours["primaryColor"]).toBe("#101217"); // the ink
    // Design System v3 (DS_V3_SPEC.md): the exact values
    const spec = { canvas: "#f4f5f7", surface: "#ffffff", soft: "#f0f1f4", "nav-active": "#e8e8e5", "kbd-surface": "#fafaf9", t1: "#101217", t2: "#3a3f4b", t3: "#5c6370", t4: "#a1a1aa",
      line: "#eceef2", "line-panel": "#e1e4ea", danger: "#b42318", bad: "#b42318", "bad-tint": "#fcebe9", "ok-text": "#126b33", "ok-tint": "#e7f5ec", "warn-text": "#9a5b06", "warn-tint": "#fcf2df", "blue-tint": "#ebf3fe", warning: "#d97706", success: "#16a34a", "neutral-dot": "#a1a1aa", action: "#101217" }; // primary buttons stay Carbon
    for (const [name, value] of Object.entries(spec)) expect(colours[name], name).toBe(value);
  });
});

describe("the dark theme (same names, dark values)", () => {
  const dark = declaredColours(css, darkCss, "#101217");
  const DARK_PAIRS: [fg: string, bg: string, kind: Kind, use: string][] = [
    ["t1", "surface", "text", "titles"],
    ["t2", "surface", "text", "secondary text"],
    ["t3", "surface", "text", "meta, eyebrow, lead"],
    ["t3", "soft", "text", "muted text on the soft fill"],
    ["t2", "soft", "text", "kind tag"],
    ["t3", "kbd-surface", "text", "key hint"],
    ["t3-canvas", "canvas", "text", "sidebar group labels and counts"],
    ["t3-canvas", "nav-active", "text", "search pill"],
    ["t2", "canvas", "text", "sidebar entry"],
    ["t1", "nav-active", "text", "current sidebar entry"],
    ["t3", "brand-soft", "text", "meta on a selected row"],
    ["action-foreground", "action", "text", "primary button (inverted)"],
    ["action-foreground", "action-hover", "text", "primary button, hover"],
    ["danger", "surface", "text", "overdue and error text"],
    ["positive", "surface", "text", "KPI subline in green"],
    ["avatar-foreground", "avatar", "text", "avatar initials"],
    ["primary-foreground", "primary-strong", "text", "blue fills under white text"],
    ["primary-text", "surface", "text", "links"],
    ["primary-text", "canvas", "text", "links on the page background"],
    ["primary-text", "soft", "text", "links on the soft fill"],
    ["primary-text", "nav-active", "text", "the selected nav entry"],
    ["primary-text", "brand-soft", "text", "blue text on the selected tint"],
    ["primary", "surface", "ui", "focus ring, progress"],
    ["primary", "canvas", "ui", "focus ring on the page background"],
    ["foreground", "background", "text", "body"],
    ["muted-foreground", "background", "text", "descriptions"],
    ["gray-500", "surface", "text", "the older screens' helper text"],
    ["gray-700", "surface", "text", "the older screens' secondary text"],
    ["gray-900", "surface", "text", "the older screens' headings"],
    ["red-700", "red-50", "text", "form error"],
    ["green-700", "green-50", "text", "success notice"],
    ["amber-800", "amber-50", "text", "warning"],
    ["blue-700", "blue-50", "text", "info notice"],
    ["ok-text", "ok-tint", "text", "healthy / live badge"],
    ["warn-text", "warn-tint", "text", "attention badge"],
    ["bad", "bad-tint", "text", "critical badge"],
    ["primary-text", "blue-tint", "text", "UAT badge, selected row"],
    ["bad", "surface", "text", "field error text, danger button"],
    ["bad-fill-foreground", "bad-fill", "text", "danger confirm"],
  ];

  it("keeps the spec's dark values", () => {
    const spec = { canvas: "#0a0b0f", surface: "#101217", line: "#1f232b", "line-panel": "#2a2e38", t1: "#f4f5f7", t2: "#c7ccd6", t3: "#98a0ae", action: "#f4f5f7", "action-foreground": "#101217", primary: "#3d8ef5", "primary-text": "#6baeff", bad: "#f87171", "bad-tint": "#2e1315", "ok-tint": "#10281a", "warn-tint": "#2c2208", "blue-tint": "#0f2542" };
    for (const [name, value] of Object.entries(spec)) expect(dark[name], name).toBe(value);
    // the selected tint is the blue at 14%, laid over the panel
    expect(dark["brand-soft"]).toBe(composite(61, 142, 245, 0.14, "#101217"));
  });

  it("redeclares only names the light theme has", () => {
    const light = declaredColours(css);
    const added = Object.keys(dark).filter((name) => !(name in light));
    expect(added).toEqual(["destructive-badge-hover"].filter((name) => !(name in light)));
  });

  it.each(DARK_PAIRS)("%s on %s (%s) meets its minimum", (fg, bg, kind, use) => {
    const ratio = contrast(dark[fg]!, dark[bg]!);
    expect(ratio, `${fg} on ${bg} (${use}) is ${ratio.toFixed(2)}:1, needs ${MIN[kind]}:1`).toBeGreaterThanOrEqual(MIN[kind]);
  });
});

describe("exempt colours are never used as text or as a control boundary", () => {
  const sources = Object.fromEntries(readSources([".ts", ".tsx"]));
  const offenders = new RegExp(`\\b(?:text|placeholder|caret|fill|stroke|accent|border-input|ring|outline)-(?:${Object.keys(EXEMPT).join("|")})\\b`);

  it("scans the sources", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20);
  });

  it("finds no raw Electric Blue used as text (it is 4.31:1 on white): text uses primary-text", () => {
    const rawBlueTextClass = /(?<![-\w])text-(?:(?:primary|brand-light)(?![-\w])|\[#1476ef\]|\[var\(--color-primary\)\])/i;
    const rawBlueTextColor = /(?<![-\w])color["']?\s*:\s*["'`]?var\(\s*--color-primary\s*\)/i;
    const hits = Object.entries(sources)
      .filter(([file]) => !file.endsWith(".test.ts") && !file.endsWith(".test.tsx"))
      .filter(([, text]) => rawBlueTextClass.test(text) || rawBlueTextColor.test(text))
      .map(([file]) => file);
    expect(hits).toEqual([]);
  });

  it("finds no decorative colours used for text or control boundaries", () => {
    const hits = Object.entries(sources)
      .filter(([file]) => !file.endsWith(".test.ts") && !file.endsWith(".test.tsx"))
      .filter(([, text]) => offenders.test(text))
      .map(([file]) => file);
    expect(hits).toEqual([]);
  });
});
