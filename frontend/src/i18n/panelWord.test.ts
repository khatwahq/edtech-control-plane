import { describe, expect, it } from "vitest";

import { AI_AR } from "@/features/khatwa-ai/text";

import { BOARD_AR } from "./designBoards";
import { FINANCE_PAGE_AR } from "./designBoardsFinancePage";

const words = Object.entries({ ...FINANCE_PAGE_AR, ...AI_AR, ...BOARD_AR });

describe("one Arabic word for one thing", () => {
  it("the panel is «اللوحة»", () => {
    // these four are reworded on the branch of the package dialogs
    const later = /^The panel (signs a new features file for \{name\}|already shows this client as)/;
    expect(words.filter(([english, arabic]) => arabic.includes("بانل") && !later.test(english))).toEqual([]);
  });

  it("Add is «ضيف», and a button's name stands in «»", () => {
    expect(words.filter(([, arabic]) => /(^|\s)أضف\s/.test(arabic) || /"[ء-ي]/.test(arabic))).toEqual([]);
    expect(BOARD_AR["What you see after Apply"]).toBe("اللي هتشوفه بعد «طبّق»");
  });
});
