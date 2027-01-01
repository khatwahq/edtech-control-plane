import { expect, it } from "vitest";

import { BOARD_AR } from "./designBoards";

const sources = import.meta.glob<string>(["../features/**/*.tsx", "../components/**/*.tsx", "!../**/*.test.tsx"], { eager: true, query: "?raw", import: "default" });
const FILES = Object.entries(sources).map(([path, text]) => [path.replace("../", ""), text] as const);

/** Names of things, the same in both languages, and a word that is a value and not a label. */
const SAME = new Set(["AI Speaking Reviewer"]);

/**
 * A screen reader says these, and no eye sees them, so English in them stays unnoticed on an Arabic page: every name of
 * a control, a table or a region, and every hidden heading, goes through the page's words.
 */
it("no label or hidden heading is written in English in the code", () => {
  const found = FILES.flatMap(([file, text]) => [
    ...text.matchAll(/\baria-label="([^"]*[A-Za-z]{3}[^"]*)"/g),
    ...text.matchAll(/\baria-label=\{`([^`$]*[A-Za-z]{3}[^`]*)`\}/g),
    ...text.matchAll(/className="sr-only">\s*([A-Za-z][^<{]*)</g),
  ].map((match) => match[1]!.trim()).filter((label) => !SAME.has(label)).map((label) => `${file}: ${label}`));
  expect(FILES.length).toBeGreaterThan(200); // the scan bites
  expect(found).toEqual([]);
});

it("every label that is a phrase of the page has its Arabic", () => {
  const phrases = FILES.flatMap(([file, text]) => [
    ...text.matchAll(/\baria-label=\{(?:tx|fill)\("((?:[^"\\]|\\.)+)"/g), ...text.matchAll(/className="sr-only">\{(?:tx|fill)\("((?:[^"\\]|\\.)+)"/g),
  ].map((match) => [file, match[1]!] as const)).filter(([file]) => !sources[`../${file}`]!.includes("useAiText") && !sources[`../${file}`]!.includes("useFinanceText"));
  expect(phrases.length).toBeGreaterThan(100);
  expect(phrases.filter(([, phrase]) => !SAME.has(phrase) && !BOARD_AR[phrase]).map((found) => found.join(": "))).toEqual([]);
});
