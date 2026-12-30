import { expect, it } from "vitest";

import { DELIVERY_TEXT, INSTALLER_TEXT, MAC_ROTATION_TEXT, REFUSAL_TEXT } from "@/features/packages/refusals";

import { BOARD_AR } from "./designBoards";
import { CLIENT_FEATURES_AR } from "./designBoardsClientFeatures";

it("says every refusal of the signer, of a delivery and of a key move in Arabic", () => {
  const sentences = [DELIVERY_TEXT, INSTALLER_TEXT, MAC_ROTATION_TEXT, REFUSAL_TEXT].flatMap((map) => Object.values(map));
  expect(sentences.filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
});

it("calls the panel «اللوحة», one word for it everywhere", () => {
  expect(Object.values(CLIENT_FEATURES_AR).filter((text) => text.includes("بانل"))).toEqual([]);
  expect(BOARD_AR["The panel has no active signing key yet."]).toBe("اللوحة لسه معندهاش مفتاح توقيع شغّال.");
});
