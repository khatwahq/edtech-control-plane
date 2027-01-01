import { describe, expect, it } from "vitest";

const files = import.meta.glob<string>("./*.ts", { query: "?raw", import: "default", eager: true });

/**
 * The panel's Arabic face draws the letter "و" much like a Latin "g": joined to a Latin word, a digit or a value
 * filled in ("{n}"), "وDocker" reads "Dockerg". Such a sentence is worded another way: a comma, or an Arabic word
 * between them ("ومعاه Docker", "والـ nginx").
 */
describe("the letter waw in the Arabic texts", () => {
  it("never stands against a Latin word, a digit or a filled-in value", () => {
    const joined = Object.entries(files)
      .filter(([name]) => !name.endsWith(".test.ts"))
      .flatMap(([name, text]) => [...text.matchAll(/(?<![ء-ي])و(?:\{|\$\{|[A-Za-z0-9])[^"'`]{0,30}/g)].map((found) => `${name}: ${found[0]}`));
    expect(joined).toEqual([]);
  });
});
