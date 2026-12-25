import { describe, expect, it } from "vitest";

import { plainRate, rateString, worthInEgp } from "./fx";

describe("A payment's exchange rate", () => {
  it("is sent as the plain decimal string the API takes, and only above zero", () => {
    expect([rateString(" 48.35 "), rateString("48")]).toEqual(["48.35", "48"]);
    expect(["48,5", "48,50", "1,250.5", "1,250"].map(rateString)).toEqual(Array(4).fill(null)); // never 485
    expect(["", "0", "0.00", "-3", "4e1", "٤٨", "48.", "1.12345678901", "12345678901"].map(rateString)).toEqual(Array(9).fill(null));
  });

  it("is written without the zeros the server pads it with", () => {
    expect([plainRate("48.5000000000"), plainRate("50.0000000000"), plainRate("50")]).toEqual(["48.5", "50", "50"]);
  });

  it("gives the worth in EGP rounded once, half up, for a currency with 2, 0 or 3 decimals", () => {
    expect(worthInEgp(100_000, "USD", "48.35")).toBe(4_835_000);
    expect(worthInEgp(1, "USD", "0.5")).toBe(1);
    expect(worthInEgp(1, "USD", "0.49")).toBe(0);
    expect(worthInEgp(1500, "JPY", "0.32")).toBe(48_000);
    expect(worthInEgp(1500, "KWD", "157.25")).toBe(23_588);
  });
});
