import { configureStore } from "@reduxjs/toolkit";
import { toast } from "sonner";

import { api } from "./api";
import { CSRF_COOKIE_NAME, readCsrfToken } from "./csrf";
import { setUnauthorizedHandler } from "./session";
import { setStepUpHandler } from "./stepUp";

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
    setStepUpHandler(null);
  });

  function stubSequence(...answers: Array<[number, unknown]>) {
    const fetchMock = vi.fn<(input: Request) => Promise<Response>>();
    for (const [status, body] of answers) {
      fetchMock.mockImplementationOnce(
        async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
      );
    }
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  const STEP_UP = { status: 403, code: "step_up_required", message: "Confirm.", fields: {}, purpose: "step_up.test" };

  it("asks for a step-up on 403 step_up_required and retries once", async () => {
    const fetchMock = stubSequence([403, STEP_UP], [201, { ok: true }]);
    const handler = vi.fn(async () => true);
    setStepUpHandler(handler);
    const result = await makeStore().dispatch(extended.endpoints.save.initiate());
    expect(handler).toHaveBeenCalledWith("step_up.test");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.data).toEqual({ ok: true });
  });

  it("never loops: a second step_up_required goes back to the caller", async () => {
    const fetchMock = stubSequence([403, STEP_UP], [403, STEP_UP]);
    const handler = vi.fn(async () => true);
    setStepUpHandler(handler);
    const result = await makeStore().dispatch(extended.endpoints.save.initiate());
    expect(handler).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.error).toMatchObject({ status: 403, code: "step_up_required", purpose: "step_up.test" });
  });

  it("does not retry when the step-up is cancelled", async () => {
    const fetchMock = stubSequence([403, STEP_UP]);
    setStepUpHandler(async () => false);
    const result = await makeStore().dispatch(extended.endpoints.save.initiate());
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.error).toMatchObject({ code: "step_up_required" });
  });

  it("asks for no code once the page that a request belongs to was left, and for the others wherever the person is", async () => {
    const store = makeStore();
    const whileOpen = vi.fn((url: string) => url !== "left/");
    const own = extended.injectEndpoints({ endpoints: (build) => ({
      left: build.mutation<unknown, void>({ query: () => ({ url: "left/", method: "POST" }), extraOptions: { whileOpen } }),
      open: build.mutation<unknown, void>({ query: () => ({ url: "open/", method: "POST" }), extraOptions: { whileOpen } }),
    }) });
    const handler = vi.fn(async () => true);
    setStepUpHandler(handler);
    const fetchMock = stubSequence([403, STEP_UP], [403, STEP_UP], [200, {}]);
    expect((await store.dispatch(own.endpoints.left.initiate())).error).toMatchObject({ code: "step_up_required" });
    expect(handler).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect((await store.dispatch(own.endpoints.open.initiate())).data).toEqual({});
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("does not open a step-up for any other 403", async () => {
    stubSequence([403, { status: 403, code: "permission_denied", message: "No.", fields: {} }]);
    const handler = vi.fn(async () => true);
    setStepUpHandler(handler);
    await makeStore().dispatch(extended.endpoints.save.initiate());
    expect(handler).not.toHaveBeenCalled();
  });

  it("tells the unauthorized handler when a session expired", async () => {
    stubSequence([401, { status: 401, code: "session_expired", message: "Sign in again.", fields: {} }]);
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    await makeStore().dispatch(extended.endpoints.ping.initiate());
    expect(onUnauthorized).toHaveBeenCalledWith("session_expired");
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
    expect(onUnauthorized).toHaveBeenCalledWith("not_authenticated");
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
