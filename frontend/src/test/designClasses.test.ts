import known from "./designClasses.known.json";
import { countFaults, designFaults } from "./designClasses";
import { readSources } from "./files";

const skipped = (path: string) => /\.test\.tsx?$|^src\/test\/|^src\/gallery\.tsx$/.test(path);
const SOURCES = readSources([".ts", ".tsx", ".css"]).filter(([path]) => !skipped(path));
const KNOWN = known as Record<string, Record<string, number>>;

describe("class names", () => {
  it.each([
    "text-gray-500", "dark:bg-red-50", "border-s-amber-200", "hover:mr-2", "-left-1", "right-[4px]", "text-right", "border-l", "rounded-l-lg", "rounded-r", "rounded-tl-[8px]",
    "float-left", "float-right", "scroll-pl-4", "scroll-pr-[3px]", "bg-white", "bg-black/50", "text-white", "text-[#fff]", "bg-[#101217]", "shadow-[0_1px_2px_#0002]",
    "bg-muted", "hover:bg-muted/50", "text-muted-foreground", "text-foreground",
  ])("finds %s", (name) => {
    expect(designFaults(`<p className="flex ${name} gap-2" />`)).toHaveLength(1);
  });

  it("leaves tokens, logical sides and words that only look alike", () => {
    expect(designFaults('"text-t2 bg-soft me-2 -start-1 text-end border-s rounded-s-lg float-start left-to-right copyright-2 text-primary-foreground bg-[color:var(--x)] #fff"')).toEqual([]);
  });

  it("lets a line through only for a reason of three words or more, and only that line", () => {
    expect(designFaults('"left-0", // design-guard: allow drawn left to right')).toEqual([]);
    expect(designFaults('<i className="left-0" /> {/* design-guard: allow drawn left to right */}')).toEqual([]);
    for (const short of ["", " chart", " a chart", " a chart */}"]) expect(designFaults(`"left-0", // design-guard: allow${short}`), short).toHaveLength(1);
    expect(designFaults('// design-guard: allow drawn left to right\n"left-0"')).toHaveLength(1);
  });

  it("reads @apply in a stylesheet, and nothing else there", () => {
    expect(designFaults(".a { @apply mr-2; }\n.b { margin-right: 2px; } /* text-left */", true)).toEqual([[1, "mr-2"]]);
  });

  // The pages not yet rebuilt on the design system still hold some: designClasses.known.json says which and how many. A file
  // may only lose them. A new file, a class an old file did not have, or one more of the same fails here.
  it("adds none, file by file and class by class", () => {
    expect(SOURCES.length).toBeGreaterThan(100);
    const more = SOURCES.flatMap(([path, source]) => {
      const before = KNOWN[path.replace("src/", "")] ?? {};
      return Object.entries(countFaults(source, path.endsWith(".css"))).filter(([name, count]) => count > (before[name] ?? 0)).map(([name, count]) => `${path}: ${name} × ${count}, ${before[name] ?? 0} known`);
    });
    expect(more).toEqual([]);
  });

  it("keeps the list true: what is gone from a file is gone from the list", () => {
    const now = Object.fromEntries(SOURCES.map(([path, source]) => [path.replace("src/", ""), countFaults(source, path.endsWith(".css"))]));
    const stale = Object.entries(KNOWN).flatMap(([path, classes]) => Object.entries(classes).filter(([name, count]) => (now[path]?.[name] ?? 0) < count).map(([name]) => `${path}: ${name}`));
    expect(stale).toEqual([]);
  });
});
