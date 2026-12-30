import { describe, expect, it } from "vitest";


import { BOARD_AR } from "./designBoards";
import { ALERTS_AR } from "./designBoardsAlerts";

const sources = import.meta.glob<string>(["../features/alerts/AlertsPage.tsx"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of the alerts", () => {
  it("has Arabic for every sentence the pages show", () => {
    const used = Object.values(sources).flatMap((source) => [...source.replace(/\/\*\*[\s\S]*?\*\//g, "").matchAll(/"([A-Z{][^"/]*)"/g)].map((match) => match[1]!));
    expect(used.length).toBeGreaterThan(45);
    expect(used.filter((text) => !(text in BOARD_AR))).toEqual([]);
  });

  it("keeps the filled places, and gives no sentence a second meaning", () => {
    for (const [english, arabic] of Object.entries(ALERTS_AR)) {
      expect(places(arabic), english).toEqual(places(english));
      expect(BOARD_AR[english], english).toBe(arabic);
    }
  });
});
