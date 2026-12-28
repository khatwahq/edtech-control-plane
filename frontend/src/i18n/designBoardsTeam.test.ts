import { describe, expect, it } from "vitest";

import { BOARD_AR } from "./designBoards";
import { TEAM_AR } from "./designBoardsTeam";

const sources = import.meta.glob<string>(["../features/rbac/{StaffPage,StaffDetails,StaffRolePicker,InviteStaffDialog,staffWords}.{ts,tsx}"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of Team and Roles", () => {
  it("has Arabic for every sentence the pages show", () => {
    expect(Object.keys(sources).length).toBeGreaterThanOrEqual(5);
    const used = Object.values(sources).flatMap((source) => [...source.matchAll(/(?:fill\((?:[^"()]*(?:\([^()]*\)[^"()]*)?\? )?|: |label: |title: |detail: |success: )"([A-Z{][^"]*)"/g)].map((match) => match[1]!));
    expect(used.length).toBeGreaterThan(40);
    expect(used.filter((text) => !(text in BOARD_AR))).toEqual([]);
  });

  it("keeps the filled places of each sentence", () => {
    for (const [english, arabic] of Object.entries(TEAM_AR)) expect(places(arabic), english).toEqual(places(english));
  });
});
