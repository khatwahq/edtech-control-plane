import { readFrontendFile, readSources } from "@/test/files";

/**
 * The panel has no native <button>: every button is the shadcn/ui Button (components/ui/button.tsx), so every click
 * target shares its variants, focus ring and disabled state. button.tsx itself renders the element and is exempt;
 * test files are exempt; shipped source is not.
 */
// Lowercase only: a native element, not the <Button> component.
const NATIVE_BUTTON = /<button\b|createElement\(\s*["'`]button["'`]/g;

export function nativeButtons(text: string): number[] {
  const lines: number[] = [];
  text.split("\n").forEach((line, index) => {
    if (line.match(NATIVE_BUTTON)) lines.push(index + 1);
  });
  return lines;
}

const shipped = readSources([".ts", ".tsx"])
  .filter(([file]) => !/\.test\.tsx?$/.test(file))
  .filter(([file]) => !file.endsWith("components/ui/button.tsx"));

describe("no native button", () => {
  it("scans the sources", () => {
    expect(shipped.length).toBeGreaterThan(50);
  });

  it("finds a native button in the bad fixture (the guard bites)", () => {
    expect(nativeButtons(readFrontendFile("src/test/fixtures/native-button.bad.txt"))).toEqual([3, 5]);
  });

  it("finds none in the shipped source", () => {
    const hits = shipped.flatMap(([file, text]) => nativeButtons(text).map((line) => `${file}:${line}`));
    expect(hits).toEqual([]);
  });
});
