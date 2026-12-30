import { toApiError } from "./errors";

describe("toApiError", () => {
  it("says an answer it cannot read in the screen's language", () => {
    const answer = { status: 502, data: "<html>" };
    expect(toApiError(answer)).toMatchObject({ code: "http_error", message: "The server returned an unexpected response." });
    document.documentElement.lang = "ar";
    expect(toApiError(answer)).toMatchObject({ code: "http_error", message: "رد السيرفر مش مفهوم." });
    document.documentElement.lang = "en";
  });

  it("keeps the current version and state of a 409 stale_version", () => {
    const current = { id: "reader", version: 3 };
    const body = { status: 409, code: "stale_version", message: "Changed.", fields: {}, version: 3, current };
    expect(toApiError({ status: 409, data: body })).toEqual({ ...body, status: 409 });
  });

  it("drops a version that comes without the state it belongs to", () => {
    const body = { status: 409, code: "stale_version", message: "Changed.", fields: {}, version: 3 };
    expect(toApiError({ status: 409, data: body })).toEqual({ status: 409, code: "stale_version", message: "Changed.", fields: {} });
  });

  it("keeps the client id of a 409 already_converted, and only a non-empty string", () => {
    const body = { code: "already_converted", message: "Converted.", fields: {}, client_id: "c1" };
    expect(toApiError({ status: 409, data: body })).toEqual({ ...body, status: 409 });
    expect(toApiError({ status: 409, data: { ...body, client_id: 7 } })).not.toHaveProperty("client_id");
    expect(toApiError({ status: 409, data: { ...body, client_id: "" } })).not.toHaveProperty("client_id");
  });

  it("keeps the matching payments of a duplicate warning, and only a list of ids", () => {
    const body = { status: 409, code: "duplicate_reference", message: "Same reference.", fields: {}, payments: ["p1", "p2"] };
    expect(toApiError({ status: 409, data: body })).toEqual({ ...body, status: 409 });
    const odd = { ...body, payments: [1, 2] };
    expect(toApiError({ status: 409, data: odd })).not.toHaveProperty("payments");
  });

  it("keeps the first gated deploy's offer only when it is whole (GAP 11b)", () => {
    const offer = {
      file: "f1", version: 1800000000, sha256_prefix: "0123456789ab", modules: ["a"], expires_at: "2027-01-14T00:00:00Z",
      server: "s1", server_label: "server-one", release: "r3", tag: "v1.3.0",
    };
    const body = { status: 409, code: "features_file_not_confirmed", message: "No file.", fields: {}, first_gated_available: true,
      first_gated: offer };  // prettier-ignore
    expect(toApiError({ status: 409, data: body })).toEqual(body);
    const partial = { ...body, first_gated: { ...offer, version: "1" } };
    expect(toApiError({ status: 409, data: partial })).toEqual({ ...body, first_gated_available: false, first_gated: undefined });
    const off = { ...body, first_gated_available: false };
    expect(toApiError({ status: 409, data: off })).not.toHaveProperty("first_gated");
  });
});
