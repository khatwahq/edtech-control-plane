import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";

import { BOARD_AR } from "@/i18n/designBoards";
import { readFrontendFile } from "@/test/files";

import { ASSET_SPECS, COLOUR_FIELDS, FONT_FIELDS, LANGUAGES, MORE_GROUPS, NAME_GROUP } from "./brandFields";
import { useBrandProblem } from "./brandProblems";

vi.mock("@/i18n", async (original) => ({ ...await original<object>(), useT: () => ({ language: "ar", dir: "rtl", t: (key: string) => key }) }));

const python = readFrontendFile("../backend/onboarding/brand_form.py");
const unescape = (text: string) => text.replace(/\\"/g, '"');
const plain = (children: ReactNode) => children;

it("every sentence the server can say about a brand field has its Arabic", () => {
  const hints = /^FORMAT_HINTS = \{([\s\S]*?)^\}/m.exec(python)![1]!;
  const rules = /^CONTRAST_RULES = \(([\s\S]*?)^\)/m.exec(python)![1]!;
  const said = [
    ...[...hints.matchAll(/": "(.+)",$/gm)].map((found) => found[1]!),
    ...[...python.matchAll(/^\s+return "([A-Z][^"]+\.)"$/gm)].map((found) => found[1]!),
    /^PLAIN_TEXT_HINT = '(.+)'$/m.exec(python)![1]!,
    ...[...rules.matchAll(/"(The [^"]+)",?$/gm)].map((found) => `${found[1]} is too faint to read: 3.2 to 1, it needs 4.5 to 1. Pick a different colour.`),
    "Too long: at most 40 characters.", "This file cannot be used (not an SVG). Upload another.", "Upload a file.",
  ].map(unescape);
  expect(said.length).toBeGreaterThan(24); // the scan bites
  const { result } = renderHook(() => useBrandProblem(), { wrapper: ({ children }) => plain(children) });
  expect(said.filter((sentence) => !/[\u0600-\u06ff]/.test(result.current(sentence)))).toEqual([]);
  expect(result.current(said.find((sentence) => sentence.includes("too faint"))!)).not.toMatch(/The |\{/);
  expect(result.current(said.find((sentence) => sentence.startsWith("Use a colour"))!)).toMatch(/#1f3a8a/); // the server's own example
});

it("every label and hint of the form has its Arabic", () => {
  const fields = [...COLOUR_FIELDS, ...FONT_FIELDS, ...NAME_GROUP.fields, ...MORE_GROUPS.flatMap((group) => group.fields)];
  const words = [...[...fields, ...ASSET_SPECS].flatMap((spec) => [spec.label, spec.hint]), ...[NAME_GROUP, ...MORE_GROUPS].flatMap((group) => [group.title, group.intro]), ...LANGUAGES.map((option) => option.label)];
  expect(words.filter((word) => word && !Object.hasOwn(BOARD_AR, word))).toEqual([]);
});
