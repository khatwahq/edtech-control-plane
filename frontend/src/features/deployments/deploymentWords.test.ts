import { BOARD_AR } from "@/i18n/designBoards";
import { DEPLOYMENTS_AR } from "@/i18n/designBoardsDeployments";

/** The lists are joined into one, and the later one wins: a word that means something else here needs a key of its own. */
it.each(["Deployment · section", "Superseded · state", "Deployments and releases · section"])("the deployments' own Arabic for “%s” is the one shown", (key) => {
  expect(DEPLOYMENTS_AR[key]).toBeTruthy();
  expect(BOARD_AR[key]).toBe(DEPLOYMENTS_AR[key]);
});
