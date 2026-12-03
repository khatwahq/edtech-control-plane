async function loadWith(content: string | null) {
  document.head.querySelectorAll("meta").forEach((meta) => meta.remove());
  if (content !== null) {
    const meta = document.createElement("meta");
    meta.name = "csp-nonce";
    meta.content = content;
    document.head.append(meta);
  }
  globalThis.__webpack_nonce__ = undefined;
  vi.resetModules();
  await import("./cspNonce");
}

describe("the CSP style nonce", () => {
  it("hands the nonce nginx wrote to the style libraries and removes the meta tag", async () => {
    await loadWith("0123456789abcdef0123456789abcdef");
    expect(globalThis.__webpack_nonce__).toBe("0123456789abcdef0123456789abcdef");
    expect(document.querySelector('meta[name="csp-nonce"]')).toBeNull();
  });

  it.each([
    ["the unreplaced placeholder (development)", "__CSP_NONCE__"],
    ["a value that is not a nonce", "x\" onload=\"1"],
    ["no meta tag", null],
  ])("sets nothing for %s", async (_label, content) => {
    await loadWith(content);
    expect(globalThis.__webpack_nonce__).toBeUndefined();
  });
});
