import { loginPathFor, safeNext } from "./safeNext";

describe("safeNext", () => {
  it.each([
    ["/clients", "/clients"],
    ["/clients?page=2#top", "/clients?page=2#top"],
  ])("keeps the relative path %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });

  it.each([
    [null],
    [""],
    ["https://evil.example/"],
    ["//evil.example"],
    ["/\\evil.example"],
    ["/\\/evil.example"],
    ["javascript:alert(1)"],
    ["clients"],
    ["/x\u0000y"],
    ["/" + "a".repeat(3000)],
  ])("refuses %s", (input) => {
    expect(safeNext(input, "/fallback")).toBe("/fallback");
  });

  it("builds the login path with an encoded next", () => {
    expect(loginPathFor("/servers?x=1")).toBe("/login?next=%2Fservers%3Fx%3D1");
    expect(loginPathFor("/")).toBe("/login");
    expect(loginPathFor("//evil.example")).toBe("/login");
  });
});
