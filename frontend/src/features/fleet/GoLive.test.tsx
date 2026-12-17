import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "./fleetApi";
import type { LiveGate } from "./goLiveApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: "2026-01-01", contract_end: null, notes: "", domain: "", version: 3,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const LIVE: ClientDetail = { ...CLIENT, stage: "live" };

const P10 = "Image-integrity gate (P10) not enabled yet: an owner decision. Until it is, every deploy to a live client is refused.";
const BACK = "Going live is one way: a live client never goes back to UAT.";
const TODAY: LiveGate = {
  client: "c1", stage: "uat", version: 3, met: false,
  back_to_uat: { allowed: false, reason: BACK },
  checks: [
    { key: "stage_uat", label: "The client is in UAT", ok: true, reason: "In UAT." },
    { key: "may_receive_updates", label: "The client may receive updates", ok: true, reason: "It may receive updates." },
    { key: "server_running", label: "A server in service runs a recorded release (its first deployment verified)", ok: true, reason: "server-a runs a recorded release." },
    { key: "offsite_backup", label: "Every server in service has an off-site backup from the last 48 hours", ok: true, reason: "Every server in service has one." },
    { key: "uat_signoff", label: "The client's UAT sign-off is recorded", ok: false, reason: "The panel cannot record a client's UAT sign-off yet." },
    { key: "image_integrity", label: "Image-integrity gate (P10)", ok: false, reason: P10 },
  ],
};
const MET: LiveGate = { ...TODAY, met: true, checks: TODAY.checks.map((check) => ({ ...check, ok: true, reason: "Met." })) };

function serve(client: ClientDetail, gate: LiveGate, overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([client]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(client);
    if (url.pathname === "/api/clients/c1/go-live/" && request.method === "GET") return Response.json(gate);
    return undefined;
  };
}

async function openClient(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Client A" }));
  return within(await screen.findByRole("dialog", { name: "Client A" }));
}

const MANAGER = meWith("clients.manage", "servers.view");

describe("The client's stage and Go live", () => {
  it("a client reader sees the stage and every check of the live gate with its reason, and no Go live", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve(CLIENT, TODAY));
    const panel = await openClient(user);
    const section = within(await panel.findByRole("region", { name: "Stage" }));
    expect(section.getByText(/UAT: the client's platform runs with test data/)).toBeVisible();
    const checks = within(await section.findByRole("list", { name: "Live gate checks" }));
    expect(checks.getAllByRole("listitem")).toHaveLength(6);
    expect(checks.getByText("Image-integrity gate (P10)")).toBeVisible();
    expect(checks.getByText(P10)).toBeVisible();
    expect(checks.getByText("Image-integrity gate (P10)").closest("p")).toHaveTextContent("Image-integrity gate (P10): not met");
    expect(checks.getByText("The client is in UAT").closest("p")).toHaveTextContent("The client is in UAT: passes");
    expect(section.queryByRole("button", { name: "Go live" })).toBeNull();
  });

  it("clients.manage: Go live is disabled while a check fails, and says why", async () => {
    const user = userEvent.setup();
    renderApp("/clients", MANAGER, serve(CLIENT, TODAY));
    const panel = await openClient(user);
    const section = within(await panel.findByRole("region", { name: "Stage" }));
    const button = await section.findByRole("button", { name: "Go live" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(/Go live is not possible yet: 2 checks are not met/);
    await user.click(button);
    expect(screen.queryByRole("dialog", { name: "Take Client A live?" })).toBeNull();
  });

  it("when every check passes: Go live with the slug typed and a fresh code, naming the version", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let proven = false;
    renderApp("/clients", MANAGER, serve(CLIENT, MET, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/go-live/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "clients.go_live" });
        bodies.push(await request.json());
        return Response.json({ client: { id: "c1", stage: "live", version: 4 } });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    const section = within(await panel.findByRole("region", { name: "Stage" }));
    await user.click(await section.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Take Client A live?" }));
    expect(dialog.getByText(/a live client never goes back to UAT/)).toBeVisible();
    const submit = dialog.getByRole("button", { name: "Go live" });
    expect(submit).toBeDisabled();
    await user.type(dialog.getByLabelText("Type client-a to confirm"), "client-b");
    expect(submit).toBeDisabled();
    await user.clear(dialog.getByLabelText("Type client-a to confirm"));
    await user.type(dialog.getByLabelText("Type client-a to confirm"), "client-a");
    await user.click(submit);
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Take Client A live?" })).toBeNull());
    expect(bodies).toEqual([{ version: 3, confirm: "client-a" }]);
  });

  it("a refusal from the server is shown in the dialog", async () => {
    const user = userEvent.setup();
    renderApp("/clients", MANAGER, serve(CLIENT, MET, (request, url) => {
      if (url.pathname === "/api/clients/c1/go-live/" && request.method === "POST") {
        return apiError(409, "live_gate_not_met", { failing: ["image_integrity"] });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(await within(await panel.findByRole("region", { name: "Stage" })).findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Take Client A live?" }));
    await user.type(dialog.getByLabelText("Type client-a to confirm"), "client-a");
    await user.click(dialog.getByRole("button", { name: "Go live" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("live_gate_not_met from the server");
  });

  it("a live client: Back to UAT is shown disabled, with the reason", async () => {
    const user = userEvent.setup();
    renderApp("/clients", MANAGER, serve(LIVE, { ...TODAY, stage: "live" }));
    const panel = await openClient(user);
    const section = within(await panel.findByRole("region", { name: "Stage" }));
    const back = await section.findByRole("button", { name: "Back to UAT" });
    expect(back).toBeDisabled();
    await waitFor(() => expect(back).toHaveAccessibleDescription(`Back to UAT is not possible. ${BACK}`));
    expect(section.queryByRole("button", { name: "Go live" })).toBeNull();
  });
});
