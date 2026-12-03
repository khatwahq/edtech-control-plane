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
});
