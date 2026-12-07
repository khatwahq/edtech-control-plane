import { readFrontendFile, readSources } from "@/test/files";

/**
 * Dates and times are written only by lib/datetime.ts: in Cairo, unambiguous ("8 Dec 2026", "8 Dec 2026, 14:55").
 * toLocaleDateString, toLocaleTimeString and Intl.DateTimeFormat follow the browser's locale and time zone
 * ("3/7/2027"), so they are allowed nowhere else; nor is toLocaleString on a date (a Date built on the same line, or a
 * value named like one). toLocaleString on a number ("1,120") is not a date and stays allowed. Test files and the test
 * helpers are exempt; shipped source is not.
 */
const ALWAYS_DATE = /\.toLocale(Date|Time)String\s*\(|Intl\.DateTimeFormat\b/;
const LOCALE_STRING = /(?:([\w$]+)|\))\s*\??\.toLocaleString\s*\(/g;
const DATE_NAME = /date|moment|time|when|stamp|day|_at$|At$/i;

export function localeDates(text: string): number[] {
  const lines: number[] = [];
  text.split("\n").forEach((line, index) => {
    const onDate =
      ALWAYS_DATE.test(line) ||
      [...line.matchAll(LOCALE_STRING)].some(([, receiver]) => /\bDate\s*\(/.test(line) || DATE_NAME.test(receiver ?? ""));
    if (onDate) lines.push(index + 1);
  });
  return lines;
}

const shipped = readSources([".ts", ".tsx"]).filter(
  ([file]) => !/\.test\.tsx?$/.test(file) && !file.startsWith("src/test/") && file !== "src/lib/datetime.ts",
);

describe("no browser-locale dates", () => {
  it("scans the sources", () => {
    expect(shipped.length).toBeGreaterThan(50);
  });

  it("finds each browser-locale date in the bad fixture, and not the number (the guard bites)", () => {
    expect(localeDates(readFrontendFile("src/test/fixtures/locale-date.bad.txt"))).toEqual([2, 3, 4, 5, 6, 8]);
  });

  it("finds none in the shipped source", () => {
    const hits = shipped.flatMap(([file, text]) => localeDates(text).map((line) => `${file}:${line}`));
    expect(hits).toEqual([]);
  });
});
