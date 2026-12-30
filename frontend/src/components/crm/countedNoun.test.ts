import { countedAr } from "./countedNoun";

it("counts in Arabic: two has its own word, 3 to 10 take the plural, the rest the singular", () => {
  expect([0, 1, 2, 3, 10, 11, 13, 102, 103].map((count) => countedAr("alerts", count)))
    .toEqual(["0 تنبيه", "1 تنبيه", "تنبيهين", "3 تنبيهات", "10 تنبيهات", "11 تنبيه", "13 تنبيه", "102 تنبيه", "103 تنبيهات"]);
  expect(["clients", "servers", "leads", "packages", "deployments"].map((noun) => countedAr(noun, 2)))
    .toEqual(["عميلين", "سيرفرين", "عميلين محتملين", "باقتين", "عمليتين نشر"]);
});

it("knows every noun a table of the panel counts", () => {
  const sources = import.meta.glob("/src/features/**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
  const nouns = Object.values(sources).flatMap((text) => (text.includes("<CrmDataTable") ? [...text.matchAll(/noun="([a-z ]+)"/g)].map((match) => match[1]!) : []));
  expect(nouns.length).toBeGreaterThan(0);
  expect(nouns.filter((noun) => !countedAr(noun, 13))).toEqual([]);
});
