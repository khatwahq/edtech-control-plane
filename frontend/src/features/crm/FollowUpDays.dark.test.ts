import { readFileSync } from "node:fs";

// `bg-white/80` has no dark override (only `bg-white` does), so these cards stayed light under near-white text.
describe("follow-up cards in dark mode", () => {
  it.each(["FollowUpItem.tsx", "FollowUpDays.tsx"])("%s uses the themed surface", (file) => {
    const source = readFileSync(`src/features/crm/${file}`, "utf8");
    expect(source).toContain("bg-surface/80");
    expect(source).not.toContain("bg-white/80");
  });
});
