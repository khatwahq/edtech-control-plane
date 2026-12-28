import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clientsText, releasedText } from "./words";

describe("the words of a release", () => {
  beforeEach(() => vi.useFakeTimers({ now: new Date("2026-12-28T10:00:00Z") }));
  afterEach(() => vi.useRealTimers());

  it("gives the year only when it is not this one", () => {
    expect(releasedText("2026-12-19T09:00:00Z", "en")).toBe("19 Dec");
    expect(releasedText("2025-12-28T09:00:00Z", "en")).toBe("28 Dec 2025");
  });

  it("counts clients in Arabic", () => {
    expect([1, 2, 6, 11, 103].map((n) => clientsText(n, "ar"))).toEqual(["عميل واحد", "عميلين", "6 عملاء", "11 عميل", "103 عملاء"]);
  });
});
