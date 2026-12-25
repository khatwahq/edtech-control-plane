import known from "./designClasses.known.json";
import { designFaults } from "./designClasses";

const SOURCES = import.meta.glob<string>(["/src/**/*.{ts,tsx}", "!/src/**/*.test.{ts,tsx}", "!/src/test/**", "!/src/gallery.tsx"], { query: "?raw", import: "default", eager: true });

describe("class names", () => {
  it("reads palette colours and left/right sides, and lets a line with a reason through", () => {
    expect(designFaults('"text-gray-500 dark:bg-red-50 hover:mr-2 -left-1 text-right border-l rounded-l-lg"')).toHaveLength(7);
    expect(designFaults('"text-t2 bg-soft me-2 -start-1 text-end border-s left-to-right copyright-2"')).toEqual([]);
    expect(designFaults('// design-guard: allow a chart drawn left to right\n"left-0"')).toEqual([]);
    expect(designFaults('// design-guard: allow\n"left-0"')).toHaveLength(1); // no reason given
  });

  // The pages not yet rebuilt on the design system still hold some: designClasses.known.json says how many. A file may only
  // lose them. A new file, or one more in an old file, fails here: use a token or a logical side.
  it("adds no palette colour and no left/right side", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(100);
    const more = Object.entries(SOURCES).flatMap(([path, source]) => {
      const faults = designFaults(source);
      const before = (known as Record<string, number>)[path.replace("/src/", "")] ?? 0;
      return faults.length > before ? [`${path}: ${faults.length}, ${before} known (${faults.join(", ")})`] : [];
    });
    expect(more).toEqual([]);
  });
});
