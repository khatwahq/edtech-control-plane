import { readFrontendFile } from "@/test/files";

import { CLIENT_SLUG, CLIENT_SLUG_MAX, RESERVED_CLIENT_SLUGS, clientSlugError } from "./clientSlug";

/** fleet's own rules, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const VALIDATORS = readFrontendFile("../backend/fleet/validators.py");
const MODELS = readFrontendFile("../backend/fleet/models.py");

describe("clientSlugError: fleet's slug rules, client-side", () => {
  it("uses the server's pattern, length and reserved names", () => {
    expect(VALIDATORS).toContain(`SLUG = re.compile(r"${CLIENT_SLUG.source}")`);
    expect(MODELS).toMatch(new RegExp(`slug = models\\.CharField\\(max_length=${CLIENT_SLUG_MAX}, unique=True`));
    const reserved = /RESERVED_SLUGS = frozenset\(\{(.+)\}\)/.exec(VALIDATORS)![1]!;
    expect([...reserved.matchAll(/"([a-z]+)"/g)].map((match) => match[1]).sort()).toEqual([...RESERVED_CLIENT_SLUGS].sort());
  });

  it.each(["sample-teacher", "a", "sample-teacher-2", "x1"])("accepts %j", (slug) => {
    expect(clientSlugError(slug)).toBeNull();
  });

  it.each(["Sample", "sample_teacher", "sample--teacher", "-sample", "sample-", "sample teacher", "sämple"])("refuses %j", (slug) => {
    expect(clientSlugError(slug)).toMatch(/^Lower-case letters/);
  });

  it("refuses a reserved name and a slug that is too long; an empty one is not an error yet", () => {
    expect(clientSlugError("mirror")).toMatch(/reserved/);
    expect(clientSlugError("a".repeat(64))).toBe("At most 63 characters.");
    expect(clientSlugError("")).toBeNull();
  });
});
