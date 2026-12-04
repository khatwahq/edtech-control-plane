import { readFrontendFile, readSources } from "@/test/files";

/**
 * Colours are written once, as theme tokens in index.css (the Khatwa palette and the CRM's fixed colours). Shipped
 * TypeScript names a token (a class such as bg-primary, or themeColor("chart-1") for a canvas) and never writes a
 * colour value: no hex, no rgb()/rgba()/hsl()/hsla(). Test files are exempt.
 */
const COLOUR_VALUE = /#[\da-f]{3,8}\b|(?:rgba?|hsla?)\(/gi;

export function colourValues(text: string): number[] {
  const lines: number[] = [];
  text.split("\n").forEach((line, index) => {
    if (line.match(COLOUR_VALUE)) lines.push(index + 1);
  });
  return lines;
}

const shipped = readSources([".ts", ".tsx"]).filter(([file]) => !/\.test\.tsx?$/.test(file));

describe("no colour values outside the theme", () => {
  it("scans the sources", () => {
    expect(shipped.length).toBeGreaterThan(50);
  });

  it("finds the colour values in the bad fixture (the guard bites)", () => {
    expect(colourValues(readFrontendFile("src/test/fixtures/colour-value.bad.txt"))).toEqual([2, 3, 4, 5]);
  });

  it("finds none in the shipped source", () => {
    const hits = shipped.flatMap(([file, text]) => colourValues(text).map((line) => `${file}:${line}`));
    expect(hits).toEqual([]);
  });
});
