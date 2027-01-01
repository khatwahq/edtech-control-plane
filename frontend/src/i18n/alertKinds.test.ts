import { readFrontendFile } from "@/test/files";

import { ALERT_KIND_TITLES } from "./alertKinds";

const TABLE = readFrontendFile("../backend/notifications/categories.py");
const KINDS = [...TABLE.matchAll(/^ {4}"([a-z_0-9.]+)": (?:NEEDS_ACTION|MONEY|PLATFORM),/gm)].map((match) => match[1]!);

/** Agreed with the backend, and not in its table on this branch yet. Once it is there, the test says to take it out here. */
const AWAITED = ["server.access_key_added"];

describe("alert titles", () => {
  it("give every kind the server can raise a title, and none it cannot", () => {
    expect(KINDS.length).toBeGreaterThan(80); // the scan bites
    expect(KINDS.filter((kind) => !Object.hasOwn(ALERT_KIND_TITLES, kind))).toEqual([]);
    expect(Object.keys(ALERT_KIND_TITLES).filter((kind) => !KINDS.includes(kind))).toEqual(AWAITED);
  });

  it("are written in both languages, each title once", () => {
    for (const [kind, { en, ar }] of Object.entries(ALERT_KIND_TITLES)) {
      expect(en, kind).not.toMatch(/[؀-ۿ]/);
      expect(ar, kind).toMatch(/[؀-ۿ]/);
    }
    for (const language of ["en", "ar"] as const) {
      const titles = Object.values(ALERT_KIND_TITLES).map((title) => title[language]);
      expect(new Set(titles).size).toBe(titles.length);
    }
  });
});
