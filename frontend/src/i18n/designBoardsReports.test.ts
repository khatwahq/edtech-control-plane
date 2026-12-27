import { describe, expect, it } from "vitest";

import { REPORT_TABS } from "@/features/reports/paths";

import { BOARD_AR } from "./designBoards";

const SOURCES = import.meta.glob("../features/reports/**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
/** Written the same in both languages. */
const SAME = new Set(["Khatwa AI", "VStream", "Excel"]);

describe("the Reports section in Arabic", () => {
  it("has Arabic for every text the pages write, and for the tabs", () => {
    const texts = Object.entries(SOURCES).filter(([file]) => !file.includes(".test.")).flatMap(([, source]) =>
      [...source.matchAll(/\b(?:tx|fill)\("((?:[^"\\]|\\.)*)"/g), ...source.matchAll(/\blabel: "((?:[^"\\]|\\.)*)"/g), ...source.matchAll(/"([^"\n]+ · report)"/g)].map((match) => match[1]!));
    expect(texts.length).toBeGreaterThan(70);
    const missing = [...new Set([...texts, ...REPORT_TABS.map((tab) => tab.label)])].filter((text) => !SAME.has(text) && !BOARD_AR[text]);
    expect(missing).toEqual([]);
  });

  it("keeps every value a sentence names", () => {
    const names = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
    const wrong = Object.entries(SOURCES).flatMap(([, source]) => [...source.matchAll(/\bfill\("((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!))
      .filter((text) => BOARD_AR[text] && String(names(text)) !== String(names(BOARD_AR[text]!)));
    expect(wrong).toEqual([]);
  });
});
