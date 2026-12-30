import { SUSPEND_REFUSAL_TEXT, SUSPENSION_STATE_TEXT } from "@/features/fleet/suspensionCodes";
import { readSources } from "@/test/files";

import { BOARD_AR } from "./designBoards";

/** Every plain string handed to tx(...) in a piece of source, both sides of a choice included. */
function sentences(source: string): string[] {
  return [...source.matchAll(/\btx\(((?:[^()"]|"(?:[^"\\]|\\.)*")*)/g)].flatMap(([, inside]) =>
    [...inside!.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!)).filter((text) => /[A-Za-z]{2}/.test(text) && !["suspend", "unsuspend"].includes(text));
}

const source = (name: string) => readSources([".tsx"]).find(([path]) => path.endsWith(name))![1];
const missing = (texts: string[]) => texts.filter((text) => !Object.hasOwn(BOARD_AR, text));

describe("Suspend and the panel's key in Arabic", () => {
  it.each(["features/fleet/Suspension.tsx", "features/packages/MacRotation.tsx", "features/packages/FeaturesFile.tsx"])("every sentence %s translates has its Arabic", (name) => {
    const found = sentences(source(name));
    expect(found.length).toBeGreaterThan(5);
    expect(missing(found)).toEqual([]);
  });

  it("so do the states and the refusals", () => {
    expect(missing([...Object.values(SUSPENSION_STATE_TEXT), ...Object.values(SUSPEND_REFUSAL_TEXT)])).toEqual([]);
  });

  it("keeps each {value} of the English", () => {
    const names = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
    for (const [en, ar] of Object.entries(BOARD_AR)) if (en.includes("{")) expect(names(ar), en).toEqual(names(en));
  });

  it("the panel is one word in the two dialogs", () => {
    for (const text of ["The panel signs a new features file for {name} without suspended mode, so the client gets back exactly its features.", "The panel signs a new features file for {name}: its current features plus suspended mode."])
      expect(BOARD_AR[text]).toMatch(/^اللوحة بتوقّع /);
    expect(Object.entries(BOARD_AR).filter(([english, arabic]) => english.startsWith("The panel already shows this client as") && arabic.includes("في اللوحة"))).toHaveLength(2);
  });
});
