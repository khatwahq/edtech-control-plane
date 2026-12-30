import { describe, expect, it } from "vitest";

import { DELIVERY_TEXT } from "@/features/packages/refusals";
import { PACKAGE_REFUSALS, SIGN_REFUSALS } from "@/features/packages/words";

import { BOARD_AR } from "./designBoards";

const sources = import.meta.glob<string>(["../features/packages/{PackagesPage,PackageEditorPage,PackageArchive,UpdateClients,ClientPackage,FeaturePicker,FeaturesFile}.tsx", "../features/packages/signerLabels.ts", "../components/crm/SettingsFrame.tsx"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of the new Settings pages", () => {
  const all = Object.values(sources).join("\n");
  // every text passed to fill/tx, on either side of a choice inside the brackets, and the tabs' labels
  const inside = [...all.matchAll(/\b(?:fill|tx)\(([^()]*)\)/g)].flatMap((call) => [...call[1]!.matchAll(/"([^"]{3,})"/g)].map((match) => match[1]!));
  const texts = new Set([...inside.filter((text) => /^[A-Z{]|^(follows|not released)/.test(text)), ...[...all.matchAll(/\{ id: "\w+", label: "([^"]+)"/g)].map((match) => match[1]!)]);

  it("finds them", () => expect(texts.size).toBeGreaterThan(40));

  it.each([...texts, ...Object.values(PACKAGE_REFUSALS), ...Object.values(SIGN_REFUSALS), ...Object.values(DELIVERY_TEXT)])("has Arabic for %s, with its values", (text) => {
    expect(BOARD_AR[text]).toBeTruthy();
    expect(places(BOARD_AR[text]!)).toEqual(places(text));
  });
});
