import { configureStore } from "@reduxjs/toolkit";
import { toast } from "sonner";

import { api } from "./api";
import { CSRF_COOKIE_NAME, readCsrfToken } from "./csrf";
import { setUnauthorizedHandler } from "./session";

const extended = api.injectEndpoints({
  endpoints: (build) => ({
    ping: build.query<unknown, void>({ query: () => "ping/" }),
    save: build.mutation<unknown, void>({ query: () => ({ url: "things/", method: "POST", body: {} }) }),
  }),
});

function makeStore() {
  return configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
  });
}

function stubFetch(status: number, body: unknown) {
  const fetchMock = vi.fn<(input: Request) => Promise<Response>>(async () =>
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function sentRequest(fetchMock: ReturnType<typeof stubFetch>): Request {
  const request = fetchMock.mock.calls[0]?.[0];
  if (!(request instanceof Request)) throw new Error("fetch was not called with a Request");
  return request;
}

describe("readCsrfToken", () => {
  it("finds the CSRF cookie by its exact name", () => {
    expect(readCsrfToken(`a=1; ${CSRF_COOKIE_NAME}=t%3Dok; b=2`)).toBe("t=ok");
    expect(readCsrfToken(`x${CSRF_COOKIE_NAME}=nope`)).toBeNull();
    expect(readCsrfToken("")).toBeNull();
  });
});

describe("baseQuery", () => {
  afterEach(() => {
    setUnauthorizedHandler(null);
  });

  it("calls the same-origin API with cookies and no Authorization header", async () => {
    const fetchMock = stubFetch(200, { ok: true });
    await makeStore().dispatch(extended.endpoints.ping.initiate());
    const request = sentRequest(fetchMock);
    expect(new URL(request.url).origin).toBe(window.location.origin);
    expect(new URL(request.url).pathname).toBe("/api/ping/");
    expect(request.credentials).toBe("include");
    // The exact header set: no credential header of any kind, no CSRF header on a GET.
    expect([...request.headers.keys()].sort()).toEqual(["accept"]);
  });

  it("sends the CSRF token on unsafe methods only", async () => {
    // jsdom refuses to let script set a __Host- cookie over http (as browsers do), so stub what the page reads.
    vi.spyOn(document, "cookie", "get").mockReturnValue(`other=1; ${CSRF_COOKIE_NAME}=abc123`);
    const fetchMock = stubFetch(201, {});
    await makeStore().dispatch(extended.endpoints.save.initiate());
    expect(sentRequest(fetchMock).headers.get("X-CSRFToken")).toBe("abc123");
  });

  it("hands a 401 to the unauthorized handler and returns the error shape", async () => {
    stubFetch(401, { status: 401, code: "not_authenticated", message: "Sign in.", fields: {} });
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    const result = await makeStore().dispatch(extended.endpoints.ping.initiate());
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    expect(result.error).toEqual({ status: 401, code: "not_authenticated", message: "Sign in.", fields: {} });
  });

  it("toasts server errors once and keeps field errors for the caller", async () => {
    const toastSpy = vi.spyOn(toast, "error");
    stubFetch(500, "<html>oops</html>");
    await makeStore().dispatch(extended.endpoints.ping.initiate());
    expect(toastSpy).toHaveBeenCalledTimes(1);

    toastSpy.mockClear();
    stubFetch(400, { status: 400, code: "invalid", message: "Some fields are invalid.", fields: { name: ["Required."] } });
    const result = await makeStore().dispatch(extended.endpoints.save.initiate());
    expect(toastSpy).not.toHaveBeenCalled();
    expect(result).toMatchObject({ error: { code: "invalid", fields: { name: ["Required."] } } });
  });

  it("turns a network failure into the error shape", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    vi.spyOn(toast, "error");
    const result = await makeStore().dispatch(extended.endpoints.ping.initiate());
    expect(result.error).toMatchObject({ status: 0, code: "fetch_error" });
  });

  it("never touches browser storage", async () => {
    const getItem = vi.spyOn(Storage.prototype, "getItem");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    stubFetch(200, {});
    await makeStore().dispatch(extended.endpoints.ping.initiate());
    expect(getItem).not.toHaveBeenCalled();
    expect(setItem).not.toHaveBeenCalled();
  });
});
