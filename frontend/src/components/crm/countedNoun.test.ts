import { countedNounAr } from "./countedNoun";

it("counts in Arabic: 3 to 10 take the plural, the rest the singular", () => {
  expect([1, 2, 3, 10, 11, 13, 103].map((count) => `${count} ${countedNounAr("alerts", count)}`))
    .toEqual(["1 تنبيه", "2 تنبيه", "3 تنبيهات", "10 تنبيهات", "11 تنبيه", "13 تنبيه", "103 تنبيهات"]);
});

it("knows every noun a table of the panel counts", () => {
  const sources = import.meta.glob("/src/features/**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
  const nouns = Object.values(sources).flatMap((text) => (text.includes("<CrmDataTable") ? [...text.matchAll(/noun="([a-z ]+)"/g)].map((match) => match[1]!) : []));
  expect(nouns.length).toBeGreaterThan(5);
  expect(nouns.filter((noun) => !countedNounAr(noun, 13))).toEqual([]);
});
