import { configureStore } from "@reduxjs/toolkit";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { createMemoryRouter, RouterProvider } from "react-router";

import { routes } from "@/app/router";
import { signOutFromMenu } from "@/test/api";
import { api } from "@/lib/api/api";
import { requestStepUp } from "@/lib/api/stepUp";

import { StepUpDialog } from "./StepUpDialog";

type Answer = [number, unknown];

/** A fetch stub that answers by "METHOD path" and records what was sent. */
function stubApi(answers: Record<string, Answer | Answer[]>) {
  const sent: Array<{ key: string; body: unknown }> = [];
  const queues = Object.fromEntries(
    Object.entries(answers).map(([key, value]) => [key, Array.isArray(value[0]) ? [...(value as Answer[])] : [value]]),
  ) as Record<string, Answer[]>;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const key = `${request.method} ${new URL(request.url).pathname}`;
      const text = await request.text();
      sent.push({ key, body: text ? JSON.parse(text) : undefined });
      const queue = queues[key] ?? [];
      const [status, body] = (queue.length > 1 ? queue.shift() : queue[0]) ?? [404, { code: "not_found", message: "" }];
      return new Response(status === 204 ? null : JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return sent;
}

function renderApp(path: string) {
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
  });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Provider store={store}>
      <RouterProvider router={router} />
      <StepUpDialog />
    </Provider>,
  );
  return router;
}

const ME = { id: "u1", email: "op@example.test", name: "Op Erator", permissions: {}, dangerous_suspended_until: null };
const INVALID = { status: 400, code: "invalid_credentials", message: "The sign-in details are not valid.", fields: {} };

describe("sign-in", () => {
  it.each([false, true])("signs in with TOTP and sends trust_device=%s", async (trustDevice) => {
    const sent = stubApi({
      "GET /api/auth/csrf/": [200, {}],
      "POST /api/auth/login/": [200, { next: "mfa_pending" }],
      "POST /api/auth/totp/verify/": [200, { next: "full" }],
      "GET /api/me/": [200, ME],
      "GET /api/auth/sessions/": [200, []],
      "GET /api/auth/devices/": [200, []],
    });
    const router = renderApp("/login?next=%2Faccount%2Fsecurity");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Email"), "op@example.test");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.type(await screen.findByLabelText("Authenticator code"), "123456");
    const trust = screen.getByRole("checkbox", { name: "Trust this device for 30 days" });
    expect(trust).not.toBeChecked();
    if (trustDevice) await user.click(trust);
    // /account/security is the old address of the account page and redirects to /account at once. Asserting the
    // current location raced that redirect (it passed only if waitFor polled in between), so record the navigations:
    // sign-in must go to `next` first, and the redirect then settles on /account.
    const seen: string[] = [];
    router.subscribe((state) => seen.push(state.location.pathname));
    await user.click(screen.getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/account"));
    expect(seen[0]).toBe("/account/security");
    expect(sent.find((s) => s.key === "POST /api/auth/totp/verify/")?.body).toEqual({ code: "123456", trust_device: trustDevice });
    expect(await screen.findByRole("heading", { name: "My account and security" })).toBeVisible();
  });

  it("goes straight to the requested page when password sign-in returns full", async () => {
    const sent = stubApi({
      "GET /api/auth/csrf/": [200, {}],
      "POST /api/auth/login/": [200, { next: "full" }],
      "GET /api/me/": [200, ME],
      "GET /api/auth/sessions/": [200, []],
      "GET /api/auth/devices/": [200, []],
    });
    const router = renderApp("/login?next=%2Faccount");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Email"), "op@example.test");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByRole("heading", { name: "My account and security" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/account");
    const requests = sent.map(({ key }) => key);
    expect(requests.filter((key) => key === "POST /api/auth/login/" || key === "GET /api/me/"))
      .toEqual(["POST /api/auth/login/", "GET /api/me/"]);
    expect(requests).not.toContain("POST /api/auth/totp/verify/");
    expect(screen.queryByLabelText("Authenticator code")).not.toBeInTheDocument();
  });

  it("shows the one generic error and never redirects to an external next", async () => {
    stubApi({ "GET /api/auth/csrf/": [200, {}], "POST /api/auth/login/": [400, INVALID] });
    renderApp("/login?next=https%3A%2F%2Fevil.example");
    expect(screen.getByTestId("next-path")).toHaveTextContent("/");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Email"), "x@example.test");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The sign-in details are not valid.");
  });

  it("accepts a recovery code and then sends the user to enrol", async () => {
    const sent = stubApi({
      "GET /api/auth/csrf/": [200, {}],
      "POST /api/auth/login/": [200, { next: "mfa_pending" }],
      "POST /api/auth/totp/verify/": [200, { next: "enrolment" }],
    });
    const router = renderApp("/login");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Email"), "op@example.test");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.click(await screen.findByRole("button", { name: /recovery code/ }));
    expect(screen.queryByRole("checkbox", { name: "Trust this device for 30 days" })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Recovery code"), "ABCDE-FGHJK");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/enrol"));
    expect(sent.find((s) => s.key === "POST /api/auth/totp/verify/")?.body).toEqual({ recovery_code: "ABCDE-FGHJK" });
  });

  it("returns to the password step when the pending sign-in expired", async () => {
    stubApi({
      "GET /api/auth/csrf/": [200, {}],
      "POST /api/auth/login/": [200, { next: "mfa_pending" }],
      "POST /api/auth/totp/verify/": [401, { status: 401, code: "session_expired", message: "", fields: {} }],
    });
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Email"), "op@example.test");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.type(await screen.findByLabelText("Authenticator code"), "123456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Your sign-in expired");
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });
});

describe("enrolment", () => {
  const linkRequest = "POST /api/auth/enrolment-link/";
  const newPassword = "a-test-only-password";

  async function openInvitation(answer: Answer, confirmation = newPassword) {
    window.history.replaceState(null, "", "/enrol#token=example-invitation");
    const sent = stubApi({ "GET /api/auth/csrf/": [200, {}], [linkRequest]: answer });
    renderApp("/enrol");
    const user = userEvent.setup();
    expect(screen.getByRole("radio", { name: "I was invited and need to choose a password" })).toBeChecked();
    await user.type(screen.getByLabelText("Email"), "invitee@example.test");
    await user.type(screen.getByLabelText("New password"), newPassword);
    await user.type(screen.getByLabelText("Confirm new password"), confirmation);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    return sent;
  }

  it("accepts an invitation with the chosen password and continues to authenticator setup", async () => {
    const sent = await openInvitation([200, { next: "enrolment" }]);
    expect(await screen.findByRole("button", { name: "Show my QR code" })).toBeInTheDocument();
    expect(sent.find((request) => request.key === linkRequest)?.body).toEqual({
      token: "example-invitation", email: "invitee@example.test", new_password: newPassword,
    });
  });

  it("requires matching passwords before redeeming an invitation", async () => {
    const sent = await openInvitation([200, {}], "different-test-password");
    expect(await screen.findByRole("alert")).toHaveTextContent("The passwords don't match.");
    expect(sent.some((request) => request.key === linkRequest)).toBe(false);
  });

  it("associates password validation errors with the new password input", async () => {
    await openInvitation([400, { code: "invalid", message: "Invalid.", fields: { new_password: ["Too common.", "Too similar."] } }]);
    expect(await screen.findByRole("alert")).toHaveTextContent("Too common. Too similar.");
    expect(screen.getByLabelText("New password")).toHaveAccessibleDescription(/Too common\. Too similar\./);
  });

  it("uses a generic link error for an invalid invitation", async () => {
    await openInvitation([400, { code: "invalid_link", message: "Internal details.", fields: {} }]);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This link is not valid, has been used or has expired, or the details don't match. Check which option applies to you, or ask for a new link.",
    );
    expect(screen.queryByText("Internal details.")).not.toBeInTheDocument();
  });

  it("takes the link token from the fragment, shows the QR, then the recovery codes once", async () => {
    window.history.replaceState(null, "", "/enrol#token=abc.def");
    const sent = stubApi({
      "GET /api/auth/csrf/": [200, {}],
      "POST /api/auth/enrolment-link/": [200, { next: "enrolment" }],
      "POST /api/auth/totp/enrol/": [200, { otpauth_uri: "otpauth://totp/CP:x?secret=JBSWY3DPEHPK3PXP", qr: ["101", "010", "101"] }],
      "POST /api/auth/totp/enrol/confirm/": [200, { recovery_codes: ["AAAAA-BBBBB", "CCCCC-DDDDD"] }],
      "GET /api/me/": [200, ME],
    });
    expect(window.location.hash).toBe("#token=abc.def");
    const router = renderApp("/enrol");
    expect(window.location.hash).toBe(""); // removed from the address bar at once
    const user = userEvent.setup();
    await user.click(screen.getByRole("radio", { name: "I already have a password (my authenticator was reset)" }));
    await user.type(screen.getByLabelText("Email"), "op@example.test");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(sent.find((s) => s.key === linkRequest)?.body).toEqual({
      token: "abc.def", email: "op@example.test", password: "a-long-password",
    });
    await user.click(await screen.findByRole("button", { name: "Show my QR code" }));
    expect(await screen.findByRole("img", { name: /QR code/ })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Authenticator code"), "654321");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("list", { name: "Recovery codes" })).toHaveTextContent("AAAAA-BBBBB");
    expect(screen.queryByRole("img", { name: /QR code/ })).not.toBeInTheDocument();

    // no download or copy button: the no-export rule (the codes are written down by hand)
    expect(screen.queryByRole("button", { name: /download|copy/i })).toBeNull();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    await user.click(screen.getByLabelText("I have stored my recovery codes"));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });
});

describe("step-up dialog", () => {
  it.each([
    { graceSeconds: 300, alwaysAsk: [], expected: "No code needed again until 00:01." },
    { graceSeconds: 300, alwaysAsk: ["step_up.test"], expected: "This action always asks for a code." },
    { graceSeconds: 0, alwaysAsk: [], expected: "" },
  ])("describes the policy with grace_seconds=$graceSeconds and always_ask=$alwaysAsk", async ({ graceSeconds, alwaysAsk, expected }) => {
    stubApi({
      "GET /api/me/": [200, { ...ME, step_up: { grace_seconds: graceSeconds, grace_until: null, always_ask: alwaysAsk } }],
    });
    renderApp("/");
    await screen.findByRole("heading", { name: "Welcome, Op Erator" });
    vi.spyOn(Date, "now").mockReturnValue(Date.UTC(2026, 11, 17, 21, 56) /* 23:56 in Cairo */);
    act(() => {
      void requestStepUp("step_up.test");
    });

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveAccessibleDescription(
      ["Test the confirmation step. Enter the code from your authenticator app.", expected].filter(Boolean).join(" "),
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Cancel" }));
  });

  it("asks for a code, proves it to the server and resolves true", async () => {
    const sent = stubApi({ "POST /api/auth/step-up/": [[400, INVALID], [204, null]] });
    renderApp("/login");
    let outcome: Promise<boolean> = Promise.resolve(false);
    act(() => {
      outcome = requestStepUp("step_up.test");
    });
    const user = userEvent.setup();
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Test the confirmation step");
    await user.type(screen.getAllByLabelText("Authenticator code").at(-1)!, "000000");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("The sign-in details are not valid.")).toBeInTheDocument();
    await user.clear(screen.getAllByLabelText("Authenticator code").at(-1)!);
    await user.type(screen.getAllByLabelText("Authenticator code").at(-1)!, "123456");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await expect(outcome).resolves.toBe(true);
    expect(sent.at(-1)?.body).toEqual({ purpose: "step_up.test", code: "123456" });
  });

  it("resolves false when cancelled", async () => {
    stubApi({});
    renderApp("/login");
    let outcome: Promise<boolean> = Promise.resolve(true);
    act(() => {
      outcome = requestStepUp("recovery_codes.regenerate");
    });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Cancel" }));
    await expect(outcome).resolves.toBe(false);
  });
});

describe("signed in", () => {
  it("signs out: the server destroys the session and the app goes to login", async () => {
    const sent = stubApi({ "GET /api/me/": [200, ME], "POST /api/auth/logout/": [204, null] });
    const router = renderApp("/");
    await signOutFromMenu(userEvent.setup());
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(sent.some((s) => s.key === "POST /api/auth/logout/")).toBe(true);
  });

  it("lists own sessions and signs another one out", async () => {
    const sessions = [
      { id: "s1", created_at: "2026-12-01T10:00:00Z", last_seen_at: "2026-12-01T10:05:00Z", ip: "10.0.0.1", current: true },
      { id: "s2", created_at: "2026-12-01T09:00:00Z", last_seen_at: "2026-12-01T09:05:00Z", ip: "10.0.0.2", current: false },
    ];
    const sent = stubApi({
      "GET /api/me/": [200, ME],
      "GET /api/auth/sessions/": [200, sessions],
      "GET /api/auth/devices/": [200, []],
      "POST /api/auth/sessions/s2/revoke/": [204, null],
    });
    renderApp("/account/security");
    expect(await screen.findByText(/10\.0\.0\.2/)).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Sign out" });
    await userEvent.setup().click(buttons.at(-1)!);
    await waitFor(() => expect(sent.some((s) => s.key === "POST /api/auth/sessions/s2/revoke/")).toBe(true));
  });
});
