import { readFrontendFile, readSources } from "@/test/files";

/**
 * Fonts and assets come from our own origin only (the planned CSP allows same-origin assets only). No third-party
 * font host, CDN or absolute URL may appear in the shipped frontend source or in index.html.
 */
const sources: [string, string][] = [...readSources([".ts", ".tsx", ".css", ".html", ".svg"]), ["index.html", readFrontendFile("index.html")]];
const shipped = sources.filter(([file]) => !/\.test\.tsx?$/.test(file));

/**
 * The SVG namespace is an identifier, not a request. The WhatsApp prefix is the form of a client's support group link,
 * named in hints and checked as text (supportLink.ts); the panel never requests or opens it (no link, CSP unchanged).
 */
const ALLOWED = [/^http:\/\/www\.w3\.org\/(?:2000\/svg|1999\/xlink)$/, /^https:\/\/chat\.whatsapp\.com\/…?$/];
const THIRD_PARTY_HOSTS =
  /fonts\.googleapis|fonts\.gstatic|googleapis\.com|gstatic\.com|cdn\.|cdnjs|unpkg\.com|jsdelivr|bootstrapcdn|typekit|fontawesome|fonts\.bunny|rsms\.me|cloudflare\.com\/ajax/i;

describe("no third-party fonts or CDN", () => {
  it("scans the sources and index.html", () => {
    expect(shipped.length).toBeGreaterThan(20);
    expect(shipped.some(([file]) => file === "index.html")).toBe(true);
  });

  it("has no absolute http(s) URL", () => {
    const hits: string[] = [];
    for (const [file, text] of shipped) {
      for (const [url] of text.matchAll(/https?:\/\/[^\s"'`)<>]+/g)) {
        if (!ALLOWED.some((ok) => ok.test(url))) hits.push(`${file}: ${url}`);
      }
    }
    expect(hits).toEqual([]);
  });

  it("has no protocol-relative URL, remote @import or remote url()", () => {
    const hits: string[] = [];
    for (const [file, text] of shipped) {
      for (const match of text.matchAll(/(?:@import\s+(?:url\()?|url\()\s*["']?(?:\/\/|https?:)[^\s"')]*/gi)) hits.push(`${file}: ${match[0]}`);
      for (const match of text.matchAll(/\b(?:src|href)\s*=\s*["']\/\/[^"']*/gi)) hits.push(`${file}: ${match[0]}`);
    }
    expect(hits).toEqual([]);
  });

  it("names no known font host or CDN", () => {
    const hits = shipped.filter(([, text]) => THIRD_PARTY_HOSTS.test(text)).map(([file]) => file);
    expect(hits).toEqual([]);
  });

  it("loads fonts only from the @fontsource packages", () => {
    const fontImports = shipped.flatMap(([file, text]) =>
      [...text.matchAll(/import\s+["']([^"']+\.css)["']/g)].map((m) => `${file}: ${m[1]}`).filter((line) => /font/i.test(line) || /@fontsource/.test(line)),
    );
    for (const line of fontImports) expect(line).toMatch(/@fontsource\//);
  });
});
