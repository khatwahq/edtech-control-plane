import { BOARD_AR } from "@/i18n/designBoards";
import { CRM_AR } from "@/i18n/designBoardsCrm";

/** The lists are joined into one, and the later one wins: a word of the CRM that means something else there needs a key of its own. */
it.each(["Timeline · section", "Done · section", "Description · section"])("the CRM's own Arabic for “%s” is the one shown", (key) => {
  expect(CRM_AR[key]).toBeTruthy();
  expect(BOARD_AR[key]).toBe(CRM_AR[key]);
});
