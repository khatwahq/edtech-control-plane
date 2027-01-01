import { describe, expect, it } from "vitest";

import { AI_AR } from "@/features/khatwa-ai/text";

import { BOARD_AR } from "./designBoards";

const modules = import.meta.glob<Record<string, unknown>>(["./designBoards*.ts", "!./*.test.ts"], { eager: true });
const sources = import.meta.glob<string>(["./designBoards*.ts", "!./*.test.ts"], { eager: true, query: "?raw", import: "default" });
/** Every list of phrases by its name: the ones spread into BOARD_AR, the finance pages' own and Khatwa AI's own. */
const lists = [
  ["AI_AR", AI_AR] as const,
  ...Object.values(modules).flatMap((module) => Object.entries(module).filter(([name]) => name.endsWith("_AR") && name !== "BOARD_AR") as [string, Record<string, string>][]),
];

/**
 * The lists are spread one over the other, so a phrase with two Arabic texts shows the last one everywhere, also where
 * the other was meant. The same meaning has one text. Another meaning has a key of its own, whose ending English does
 * not show ("Lead · section"; see useBoardText).
 */
describe("one English phrase has one Arabic text", () => {
  it("finds the lists", () => {
    const names = lists.map(([name]) => name);
    expect(names).toEqual(expect.arrayContaining(["AI_AR", "FINANCE_PAGE_AR", "CRM_AR", "EXPENSES_AR", "PAYMENTS_AR"]));
    expect(names.length).toBeGreaterThan(25);
  });

  it("across the lists", () => {
    const seen = new Map<string, [string, string]>();
    const clashes: string[] = [];
    for (const [name, list] of [["BOARD_AR", BOARD_AR] as const, ...lists]) {
      for (const [english, arabic] of Object.entries(list)) {
        const first = seen.get(english);
        if (!first) seen.set(english, [name, arabic]);
        else if (first[1] !== arabic) clashes.push(`${english}: ${first[1]} (${first[0]}), ${arabic} (${name})`);
      }
    }
    expect(clashes).toEqual([]);
  });

  it("inside designBoards.ts too, where a later line hides an earlier list", () => {
    const own = new Map<string, Set<string>>();
    for (const source of Object.values(sources)) {
      for (const [, english, arabic] of source.matchAll(/"((?:[^"\\]|\\.)+)":\s*"((?:[^"\\]|\\.)*)"/g)) own.set(english!, (own.get(english!) ?? new Set()).add(arabic!));
    }
    expect(own.size).toBeGreaterThan(3000);
    expect([...own].filter(([, texts]) => texts.size > 1).map(([english, texts]) => `${english}: ${[...texts].join(" / ")}`)).toEqual([]);
  });
});
