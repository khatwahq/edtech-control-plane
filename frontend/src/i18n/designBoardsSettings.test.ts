import { describe, expect, it } from "vitest";

import { PACKAGE_REFUSALS } from "@/features/packages/words";

import { BOARD_AR } from "./designBoards";

const sources = import.meta.glob<string>(["../features/packages/{PackagesPage,PackageEditorPage,PackageArchive,UpdateClients}.tsx", "../components/crm/SettingsFrame.tsx"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of the new Settings pages", () => {
  const all = Object.values(sources).join("\n");
  // every text between quotes that starts with a capital or a {value} and is passed to fill/tx, or names a label
  const texts = new Set([...all.matchAll(/(?:\b(?:fill|tx)\(|\blabel: |\? |: |\?\? )"([A-Z{][^"]*)"/g)].map((match) => match[1]!));

  it("finds them", () => expect(texts.size).toBeGreaterThan(40));

  it.each([...texts, ...Object.values(PACKAGE_REFUSALS)])("has Arabic for %s, with its values", (text) => {
    expect(BOARD_AR[text]).toBeTruthy();
    expect(places(BOARD_AR[text]!)).toEqual(places(text));
  });
});
