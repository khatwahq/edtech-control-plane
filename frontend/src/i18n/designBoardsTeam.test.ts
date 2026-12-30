import { describe, expect, it } from "vitest";

import { PERMISSION_GROUPS } from "@/features/rbac/permissionWords";

import { BOARD_AR } from "./designBoards";
import { TEAM_AR } from "./designBoardsTeam";

const sources = import.meta.glob<string>(["../features/rbac/{StaffPage,StaffDetails,StaffRolePicker,InviteStaffDialog,staffWords,RolesPage,RoleEditor,PermissionPicker}.{ts,tsx}", "../features/settings/GeneralPage.tsx"], { query: "?raw", import: "default", eager: true });
const catalogs = import.meta.glob<string>(["../../../backend/*/permission_catalog.py", "../../../backend/rbac/catalog.py"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of Team and Roles", () => {
  it("has Arabic for every sentence the pages show", () => {
    expect(Object.keys(sources).length).toBeGreaterThanOrEqual(5);
    const used = Object.values(sources).flatMap((source) => [...source.matchAll(/(?:fill\((?:[^"()]*(?:\([^()]*\)[^"()]*)?\? )?|: |label: |text: |title: |detail: |success: )"([A-Z{][^"]*)"/g)].map((match) => match[1]!));
    expect(used.length).toBeGreaterThan(40);
    expect(used.filter((text) => text !== "English" && !(text in BOARD_AR))).toEqual([]);
  });

  it("keeps the filled places of each sentence", () => {
    for (const [english, arabic] of Object.entries(TEAM_AR)) expect(places(arabic), english).toEqual(places(english));
  });

  it("says in a plain sentence, in both languages, what every permission of the server's catalog allows", () => {
    const keys = Object.entries(catalogs).flatMap(([path, source]) => [...source.matchAll(path.endsWith("/rbac/catalog.py") ? /^register\(\s*"([a-z_.]+)"/gm : /"key":\s*"([a-z_.]+)"/g)].map((match) => match[1]!));
    expect(keys.length).toBeGreaterThan(45);
    const texts: Record<string, string> = Object.assign({}, ...PERMISSION_GROUPS.map((group) => group.texts));
    expect(keys.filter((key) => !(key in texts))).toEqual([]);
    expect([...PERMISSION_GROUPS.map((group) => group.title), ...Object.values(texts)].filter((text) => !(text in BOARD_AR))).toEqual([]);
  });
});
