import { readFrontendFile } from "@/test/files";

import { contrast } from "./contrast";

/**
 * Text contrast of the v2 tokens (styles/tokens.css) and of the dark rules that re-point the existing pages at them
 * (styles/dark.css), in light and in dark, the way the platform's tokens.contrast.test.ts measures its tokens. The CSS is
 * evaluated as the browser would: var(), color-mix(in srgb, ...) and the colours of index.css. Nothing is pinned by hand.
 */
const INDEX = readFrontendFile("src/index.css");
const TOKENS = readFrontendFile("src/styles/tokens.css");
const DARK = readFrontendFile("src/styles/dark.css");

type Vars = Record<string, string>;

function block(css: string, selector: string): Vars {
  const start = css.indexOf(`\n${selector} {`);
  if (start < 0) throw new Error(`no ${selector} block`);
  const body = css.slice(start, css.indexOf("\n}", start));
  return Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(([, k, v]) => [k!, v!.trim()]));
}

const hex = (n: number[]) => "#" + n.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
const rgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));

function splitArgs(s: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let cur = "";
  for (const ch of s) {
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (ch === "," && depth === 0) { out.push(cur.trim()); cur = ""; } else cur += ch;
  }
  return [...out, cur.trim()];
}

function resolve(value: string, vars: Vars): string {
  const v = value.trim();
  const ref = /^var\((--[\w-]+)\)$/.exec(v);
  if (ref) return resolve(vars[ref[1]!] ?? "", vars);
  const mix = /^color-mix\(in srgb,\s*(.+)\)$/.exec(v);
  if (mix) {
    const [a, b] = splitArgs(mix[1]!) as [string, string];
    const [ca, pa] = /^(.+?)\s+(\d+)%$/.exec(a)!.slice(1) as [string, string];
    const x = rgb(resolve(ca, vars));
    const y = rgb(resolve(b, vars));
    const p = Number(pa) / 100;
    return hex(x.map((c, i) => c * p + y[i]! * (1 - p)));
  }
  if (/^#[0-9a-f]{6}$/i.test(v)) return v.toLowerCase();
  if (/^#[0-9a-f]{3}$/i.test(v)) return `#${[...v.slice(1)].map((c) => c + c).join("")}`.toLowerCase();
  throw new Error(`cannot evaluate ${v}`);
}

/** The colours of index.css (the theme: --color-primary, --color-gray-500, ...), by their variable names. */
const THEME: Vars = Object.fromEntries([...INDEX.matchAll(/^ {2}(--color-[\w-]+): (#[\da-f]{3,6});/gim)].map(([, k, v]) => [k!, v!]));
const LIGHT: Vars = { ...THEME, ...block(TOKENS, ":root") };
const DARK_VARS: Vars = { ...LIGHT, ...block(TOKENS, ".dark"), ...block(DARK, ".dark") };
const MODES = [["light", LIGHT], ["dark", DARK_VARS]] as const;

const get = (vars: Vars, name: string) => resolve(`var(${name})`, vars);
const SURFACES = ["--ui-surface-page", "--ui-surface-card", "--ui-surface-sunken"];
const TEXT = ["--ui-ink", "--ui-ink-soft", "--ui-ink-muted"];

describe("v2 tokens", () => {
  it("are read from the stylesheets", () => {
    expect(THEME["--color-primary"]).toBe("#4F46E5");
    expect(LIGHT["--ui-surface-card"]).toBeDefined();
    expect(DARK_VARS["--ui-surface-card"]).toBe("var(--ui-dark-card)");
  });

  it.each(MODES)("%s: ink, ink-soft and ink-muted reach 4.5:1 on the page, the card and the sunken surface", (_mode, vars) => {
    for (const bg of SURFACES) for (const fg of TEXT) {
      expect(contrast(get(vars, fg), get(vars, bg)), `${fg} ${get(vars, fg)} on ${bg} ${get(vars, bg)}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(MODES)("%s: the kit's status, tint and fill pairs reach 4.5:1", (_mode, vars) => {
    const pairs = [
      ["--ui-bad", "--ui-bad-bg"], ["--ui-warn", "--ui-warn-bg"], ["--ui-good", "--ui-good-bg"],
      ["--ui-primary-ink", "--ui-tint-primary"], ["--ui-accent-ink", "--ui-tint-accent"],
      ["--ui-on-primary", "--ui-brand-primary"], ["--ui-on-accent", "--ui-brand-accent"],
      ["--ui-primary-ink", "--ui-surface-card"], ["--ui-primary-ink", "--ui-surface-page"],
      ...["--ui-bad", "--ui-warn", "--ui-good"].flatMap((fg) => [[fg, "--ui-surface-card"], [fg, "--ui-surface-sunken"]]),
    ] as const;
    for (const [fg, bg] of pairs) {
      expect(contrast(get(vars, fg), get(vars, bg)), `${fg} ${get(vars, fg)} on ${bg} ${get(vars, bg)}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("dark: cards read as cards on the page (1.5:1, the platform's rule) and the card's edge is visible", () => {
    expect(contrast(get(DARK_VARS, "--ui-surface-card"), get(DARK_VARS, "--ui-surface-page"))).toBeGreaterThanOrEqual(1.5);
    expect(contrast(get(DARK_VARS, "--ui-line-strong"), get(DARK_VARS, "--ui-surface-card"))).toBeGreaterThanOrEqual(1.5);
  });
});

describe("dark rules for the existing pages (styles/dark.css)", () => {
  const dark = DARK_VARS;
  const textRule = (cls: string) => new RegExp(`\\.dark \\.${cls} \\{ color: ([^;]+); \\}`).exec(DARK)?.[1];

  it("gives every gray text shade the pages use a light colour that reads on the dark card and its soft surface", () => {
    for (const shade of [400, 500, 600, 700, 800, 900]) {
      const value = textRule(`text-gray-${shade}`);
      expect(value, `text-gray-${shade}`).toBeDefined();
      const ink = resolve(value!, dark);
      for (const bg of ["--ui-surface-card", "--ui-surface-sunken", "--color-gray-50", "--color-gray-100"]) {
        expect(contrast(ink, get(dark, bg)), `text-gray-${shade} ${ink} on ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("the Overview cards' dark tints keep their text readable", () => {
    for (const tint of ["yellow_card_soft", "red_card_soft", "green_card_soft"]) {
      for (const shade of [700, 800]) {
        const ink = resolve(textRule(`text-gray-${shade}`)!, dark);
        const rule = new RegExp(`\\.dark \\.bg-${tint} \\{ background-color: ([^;]+); \\}`).exec(DARK)?.[1];
        expect(rule, `.dark .bg-${tint}`).toBeDefined();
        expect(contrast(ink, resolve(rule!, dark)), `text-gray-${shade} on ${tint}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it.each(["red", "green", "emerald", "amber", "orange", "yellow", "blue", "indigo", "purple", "teal", "sky"])(
    "%s: the notice text colours read on the dark tints and on the card", (family) => {
      const ink = get(dark, `--color-${family}-300`);
      for (const tint of [50, 100, 200]) {
        expect(contrast(ink, get(dark, `--color-${family}-${tint}`)), `${family}-300 on ${family}-${tint}`).toBeGreaterThanOrEqual(4.5);
      }
      expect(contrast(ink, get(dark, "--ui-surface-card"))).toBeGreaterThanOrEqual(4.5);
      for (const shade of [500, 600, 700, 800, 900]) expect(textRule(`text-${family}-${shade}`)).toBe(`var(--color-${family}-300)`);
    });

  it("turns white backgrounds and the primary text colour into the dark card and the light primary ink", () => {
    expect(DARK).toContain(".dark .bg-white { background-color: var(--ui-surface-card); }");
    expect(DARK).toMatch(/\.dark \.text-primary,\n\.dark \.hover\\:text-primary:hover \{ color: var\(--ui-primary-ink\); \}/);
  });

  it("is imported by index.css right after the tokens", () => {
    expect(INDEX).toMatch(/@import "\.\/styles\/tokens\.css";\n@import "\.\/styles\/dark\.css";/);
  });
});
