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
  ["ink", "surface", "text", "body and headings on white"],
  ["ink", "surface-soft", "text", "body and headings on the soft surface"],
  ["ink", "white", "text", "QR code (white tile)"],
  ["ink", "info-soft", "text", "notice text"],
  ["ink-muted", "surface", "text", "muted text and placeholders, on white only"],
  ["ink-muted-on-soft", "surface-soft", "text", "muted text on the soft surface"],
  ["ink-muted-on-soft", "surface", "text", "muted text where the surface is unknown"],
  ["primary", "surface", "text", "links and selected text on white"],
  ["primary", "surface-soft", "text", "selected navigation entry"],
  ["on-primary", "primary", "text", "primary button"],
  ["on-primary", "primary-hover", "text", "primary button, hover"],
  ["on-primary", "primary-active", "text", "primary button, pressed"],
  ["on-primary", "error", "text", "danger button"],
  ["on-primary", "error-hover", "text", "danger button, hover and pressed"],
  ["success", "surface", "text", "success text"],
  ["success", "success-soft", "text", "success notice"],
  ["warning", "surface", "text", "warning text"],
  ["warning", "warning-soft", "text", "warning notice"],
  ["error", "surface", "text", "error text"],
  ["error", "error-soft", "text", "form error"],
  ["info", "surface", "text", "info text (pending approval)"],
  ["info", "info-soft", "text", "info notice (pending approval)"],
  ["primary", "surface", "ui", "focus ring on white"],
  ["primary", "surface-soft", "ui", "focus ring on the soft surface"],
  ["border-input", "surface", "ui", "input and secondary-button outline on white"],
  ["border-input", "surface-soft", "ui", "control outline on the soft surface"],
  ["ink-muted", "surface-soft", "ui", "empty-state icon on the soft surface"],
  ["info", "info-soft", "ui", "info icon and border"],
  ["success", "success-soft", "ui", "success icon and border"],
  ["warning", "warning-soft", "ui", "warning icon and border"],
  ["error", "error-soft", "ui", "error icon and border"],
];

/** Colours that are deliberately not a text or control colour. */
const EXEMPT: Record<string, string> = {
  border: "dividers and card edges only (1.23:1 on white); never a control boundary",
  lavender: "decorative only; never text",
};

function declaredColours(): Record<string, string> {
  const theme = /@theme\s*{([\s\S]*?)\n}/.exec(css)?.[1] ?? "";
  const colours: Record<string, string> = {};
  for (const [, name, value] of theme.matchAll(/--color-([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    if (name && value) colours[name] = value;
  }
  return colours;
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
    expect(ratio, `${fg} on ${bg} (${use}) is ${ratio.toFixed(2)}:1, needs ${MIN[kind]}:1`).toBeGreaterThanOrEqual(MIN[kind]);
  });

  it("classifies every colour token", () => {
    const used = new Set(PAIRS.flatMap(([fg, bg]) => [fg, bg]));
    const unclassified = Object.keys(colours).filter((name) => !used.has(name) && !(name in EXEMPT));
    expect(unclassified, "add a contrast pair for it, or list it in EXEMPT with a reason").toEqual([]);
  });

  it("keeps the exempt colours out of every pair", () => {
    const used = new Set(PAIRS.flatMap(([fg, bg]) => [fg, bg]));
    for (const name of Object.keys(EXEMPT)) expect(used.has(name), `${name} is exempt, so it may not carry text or a boundary`).toBe(false);
  });

  it("keeps the documented anchors", () => {
    expect(colours["primary"]).toBe("#4f46e5");
    expect(colours["ink"]).toBe("#111827");
    expect(colours["surface-soft"]).toBe("#f5f5ff");
    expect(colours["lavender"]).toBe("#a5b4fc");
  });
});

describe("exempt colours are never used as text or as a control boundary", () => {
  const sources = Object.fromEntries(readSources([".ts", ".tsx"]));
  const offenders = /\b(?:text|placeholder|caret|fill|stroke|accent|border-input|ring|outline)-(?:lavender|border)\b/;

  it("scans the sources", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20);
  });

  it("finds no text-lavender, outline-border and the like", () => {
    const hits = Object.entries(sources)
      .filter(([file]) => !file.endsWith(".test.ts") && !file.endsWith(".test.tsx"))
      .filter(([, text]) => offenders.test(text))
      .map(([file]) => file);
    expect(hits).toEqual([]);
  });
});
