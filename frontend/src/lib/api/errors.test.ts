import { toApiError } from "./errors";

describe("toApiError", () => {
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
});
