import { readFrontendFile, readSources } from "@/test/files";

/**
 * The panel has no native <select>: every choice is the CRM's select (components/ui/select-field.tsx, Radix), so it
 * looks and behaves the same on every page. Test files are exempt; shipped source is not.
 */
// Lowercase only: a native element, not Radix's <Select> component.
const NATIVE_SELECT = /<select\b|createElement\(\s*["'`]select["'`]/g;

export function nativeSelects(text: string): number[] {
  const lines: number[] = [];
  text.split("\n").forEach((line, index) => {
    if (line.match(NATIVE_SELECT)) lines.push(index + 1);
  });
  return lines;
}

const shipped = readSources([".ts", ".tsx"]).filter(([file]) => !/\.test\.tsx?$/.test(file));

describe("no native select", () => {
  it("scans the sources", () => {
    expect(shipped.length).toBeGreaterThan(50);
  });

  it("finds a native select in the bad fixture (the guard bites)", () => {
    expect(nativeSelects(readFrontendFile("src/test/fixtures/native-select.bad.txt"))).toEqual([3, 5]);
  });

  it("finds none in the shipped source", () => {
    const hits = shipped.flatMap(([file, text]) => nativeSelects(text).map((line) => `${file}:${line}`));
    expect(hits).toEqual([]);
  });
});
