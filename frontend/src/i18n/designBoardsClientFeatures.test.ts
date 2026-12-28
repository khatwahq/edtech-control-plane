import { expect, it } from "vitest";

import { DELIVERY_TEXT, INSTALLER_TEXT, MAC_ROTATION_TEXT, REFUSAL_TEXT } from "@/features/packages/refusals";

import { BOARD_AR } from "./designBoards";

it("says every refusal of the signer, of a delivery and of a key move in Arabic", () => {
  const sentences = [DELIVERY_TEXT, INSTALLER_TEXT, MAC_ROTATION_TEXT, REFUSAL_TEXT].flatMap((map) => Object.values(map));
  expect(sentences.filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
});
