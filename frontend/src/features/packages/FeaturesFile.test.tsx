import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "@/features/fleet/fleetApi";
import { STEP_UP_LABELS } from "@/features/auth/authApi";
import type { ClientPackage } from "./packagesApi";
import { deliveryText, refusalText } from "./refusals";
import type { Deliveries, Delivery, FeatureFile, MacRotation, MacRotationCheck, SigningRequest } from "./signerApi";
import { macRotationText } from "./refusals";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: "2026-01-01", contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const CHOSEN: ClientPackage = {
  client: "c1", version: 3, delivered: false, note: "",
  chosen_package: {
    package: { id: "p1", name: "Courses only", version: 2, archived: false }, package_version: 2, custom: false, outdated: false, matches_package: true,
    features: ["interactive_questions"], reason: "Signed the small plan", chosen_at: "2026-12-06T10:00:00Z",
  },
};
const BASE: SigningRequest = {
  id: "r1", client: "c1", kind: "sign", features: ["interactive_questions"], package: "p1", package_version: 2,
  reason: "Customer asked for the small plan", requested_by: "signer@example.test", state: "pending", risky: null,
  hold_started_at: null, hold_ends_at: null, removed: null, approved_by: null, approved_at: null, refusal: "", decided_at: null,
  created_at: "2026-12-08T10:00:00Z",
};
// 12:30 UTC is 14:30 in Cairo (UTC+2 in December): the banner must say the Cairo time, whatever the browser's zone
const HELD: SigningRequest = {
  ...BASE, id: "r2", state: "held", risky: true, hold_started_at: "2026-12-08T11:30:00Z", hold_ends_at: "2026-12-08T12:30:00Z",
  removed: ["exams"], reason: "Contract ended for exams",
};
const FILE: FeatureFile = {
  id: "f1", client: "c1", version: 1765190000, issued_at: "2026-12-08T10:00:00Z", expires_at: "2027-01-07T10:00:00Z",
  enabled: ["interactive_questions", "lecture_chapters"], package: "p1", package_name: "Courses only", package_version: 2,
  request: "r1", sha256: "0".repeat(64), state: "signed", signer_fingerprint: `sha256:${"ab".repeat(32)}`, rotation: false, mac_rotation: null,
  support_link_included: false, created_at: "2026-12-08T10:00:00Z",
};
const NO_DELIVERIES: Deliveries = { servers: [], confirmed: null, results: [] };
const OWNER_ROLE = { roles: [{ id: "r0", name: "Owner", is_system: true }] };

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function serve(requests: SigningRequest[], files: FeatureFile[] = [], overrides: Handler = () => undefined, deliveries: Deliveries = NO_DELIVERIES): Handler {
  return async (request, url) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([CLIENT]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/clients/c1/package/" && request.method === "GET") return Response.json(CHOSEN);
    if (url.pathname === "/api/clients/c1/features/sign/" && request.method === "GET") return Response.json(CHOSEN);
    if (url.pathname === "/api/clients/c1/features/requests/") return Response.json({ results: requests });
    if (url.pathname === "/api/clients/c1/features/files/") return Response.json({ results: files });
    if (url.pathname === "/api/clients/c1/features/deliveries/") return Response.json(deliveries);
    if (url.pathname === "/api/clients/c1/features/mac-rotation/" && request.method === "GET") return Response.json({ results: [] });
    if (url.pathname === "/api/features/catalog/") return Response.json({ platform_source: "", platform_commit: "", features: [] });
    return undefined;
  };
}

async function openTab(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
  const panel = within(await screen.findByRole("dialog", { name: "Client A" }));
  await user.click(panel.getByRole("tab", { name: "Features file" }));
  await panel.findByRole("heading", { name: "Features file" });
  return panel;
}

async function openSignDialog(user: ReturnType<typeof userEvent.setup>) {
  const panel = await openTab(user);
  await user.click(await panel.findByRole("button", { name: "Sign features file" }));
  return within(await screen.findByRole("dialog", { name: "Sign the features file for Client A" }));
}

describe("The features file tab", () => {
  it("is not offered without features.manage or features.sign, and asks nothing about signing", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", meWith("clients.view"), serve([]));
    await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
    const panel = within(await screen.findByRole("dialog", { name: "Client A" }));
    expect(panel.queryByRole("tab", { name: "Features file" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/features/"))).toEqual([]);
  });

  it("hides the sign button without features.sign (no disabled tease) but lists requests and files", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([BASE], [FILE]));
    const panel = await openTab(user);
    expect(await panel.findByRole("table", { name: "Signing requests" })).toBeVisible();
    expect(panel.queryByRole("button", { name: /Sign features file/ })).toBeNull();
  });

  it("hides the sign button for an archived client", async () => {
    const user = userEvent.setup();
    const archived = { ...CLIENT, status: "archived" };
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [], (_request, url) =>
      url.pathname === "/api/clients/c1/" ? Response.json(archived) : url.pathname === "/api/clients/" ? Response.json(page([archived])) : undefined));
    const panel = await openTab(user);
    expect(await panel.findByText("No features file has been asked for this client yet.")).toBeVisible();
    expect(panel.queryByRole("button", { name: /Sign features file/ })).toBeNull();
  });

  it("signs with a required reason, the chosen version and a fresh code for features.sign", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const purposes: string[] = [];
    let proven = false;
    let requests: SigningRequest[] = [];
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [], async (request, url) => {
      if (url.pathname === "/api/clients/c1/features/requests/") return Response.json({ results: requests });
      if (url.pathname === "/api/auth/step-up/") {
        purposes.push(((await request.json()) as { purpose: string }).purpose);
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/features/sign/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.sign" });
        bodies.push(await request.json());
        requests = [BASE];
        return Response.json(BASE, { status: 202 });
      }
      return undefined;
    }));
    const dialog = await openSignDialog(user);
    expect(await dialog.findByText("Courses only version 2")).toBeVisible();
    const send = dialog.getByRole("button", { name: "Ask the signer to sign" });
    expect(send).toBeDisabled(); // the reason is required
    await user.type(dialog.getByLabelText("Reason"), "   ");
    expect(send).toBeDisabled(); // blank is no reason
    await user.clear(dialog.getByLabelText("Reason"));
    await user.type(dialog.getByLabelText("Reason"), "Customer asked for the small plan");
    await user.click(send);
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Sign a features file/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Sign the features file/ })).toBeNull());
    expect(purposes).toEqual(["features.sign"]);
    expect(bodies).toEqual([{ version: 3, reason: "Customer asked for the small plan" }]);
    const latest = within(await screen.findByLabelText("Latest request"));
    expect(await latest.findByText("Waiting for the signer.")).toBeVisible();
  });

  it("answers a 409 with the panel's conflict message and sends the next try on the current version", async () => {
    const user = userEvent.setup();
    const bodies: { version: number }[] = [];
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [], async (request, url) => {
      if (url.pathname === "/api/clients/c1/features/sign/" && request.method === "POST") {
        bodies.push((await request.json()) as { version: number });
        if (bodies.length === 1) return apiError(409, "stale_version", { version: 4, current: { ...CHOSEN, version: 4 } });
        return Response.json(BASE, { status: 202 });
      }
      return undefined;
    }));
    const dialog = await openSignDialog(user);
    await user.type(await dialog.findByLabelText("Reason"), "Asked");
    await user.click(dialog.getByRole("button", { name: "Ask the signer to sign" }));
    expect(await dialog.findByText(/The client's choice changed meanwhile/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Ask the signer to sign" }));
    await waitFor(() => expect(bodies.map((body) => body.version)).toEqual([3, 4]));
  });

  it("answers a 428 with the panel's out-of-date message", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [], (request, url) =>
      url.pathname === "/api/clients/c1/features/sign/" && request.method === "POST" ? apiError(428, "version_required") : undefined));
    const dialog = await openSignDialog(user);
    await user.type(await dialog.findByLabelText("Reason"), "Asked");
    await user.click(dialog.getByRole("button", { name: "Ask the signer to sign" }));
    expect(await dialog.findByText("This page is out of date. Reload it and try again.")).toBeVisible();
  });

  it("shows a reason refused by the server next to the field", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [], (request, url) =>
      url.pathname === "/api/clients/c1/features/sign/" && request.method === "POST"
        ? apiError(400, "invalid", { fields: { reason: ["Give a reason."] } }) : undefined));
    const dialog = await openSignDialog(user);
    await user.type(await dialog.findByLabelText("Reason"), "x");
    await user.click(dialog.getByRole("button", { name: "Ask the signer to sign" }));
    expect(await dialog.findByText("Give a reason.")).toBeVisible();
  });

  it("asks to choose a package first when none is chosen", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [], (request, url) =>
      url.pathname === "/api/clients/c1/features/sign/" && request.method === "GET"
        ? Response.json({ ...CHOSEN, version: 0, chosen_package: null }) : undefined));
    const dialog = await openSignDialog(user);
    expect(await dialog.findByText(/Choose a package for this client first/)).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Ask the signer to sign" })).toBeNull();
  });

  it.each([
    ["pending", BASE, "Waiting for the signer."],
    ["signed", { ...BASE, state: "signed", decided_at: "2026-12-08T10:01:00Z" }, /Signed .*Its delivery is shown in the signed files below\./],
    ["refused", { ...BASE, state: "refused", refusal: "file_pending", decided_at: "2026-12-08T10:01:00Z" }, `Refused: ${refusalText("file_pending")}`],
    ["refused with an unknown code", { ...BASE, state: "refused", refusal: "brand_new_code", decided_at: "2026-12-08T10:01:00Z" }, "Refused: brand_new_code"],
    ["cancelled", { ...BASE, state: "cancelled", decided_at: "2026-12-08T10:01:00Z" }, /Cancelled .+\.$/],
    ["held", HELD, "Held until 8 Dec 2026, 14:30 (Cairo time)."],
  ] as [string, SigningRequest, string | RegExp][])("shows a %s request's state", async (_name, row, text) => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([row]));
    const panel = await openTab(user);
    expect(await panel.findByLabelText("Latest request")).toHaveTextContent(text);
  });

  it("shows a held request's banner, with its Cairo end time, and Cancel for an Owner after a confirm and a fresh code", async () => {
    const user = userEvent.setup();
    const purposes: string[] = [];
    let proven = false;
    let cancelled = 0;
    renderApp("/clients", { ...meWith("clients.view", "features.sign"), ...OWNER_ROLE }, serve([HELD], [], async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        purposes.push(((await request.json()) as { purpose: string }).purpose);
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/features/requests/r2/cancel/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.hold_cancel" });
        cancelled += 1;
        return Response.json({ ...HELD, state: "cancelled" });
      }
      return undefined;
    }));
    const panel = await openTab(user);
    const banner = within(await panel.findByRole("region", { name: "Held features file" }));
    expect(banner.getByRole("heading", { name: "Features file held until 8 Dec 2026, 14:30 (Cairo time)" })).toBeVisible();
    expect(banner.getByText("exams")).toBeVisible(); // what it removes
    expect(banner.getByText("signer@example.test")).toBeVisible();
    expect(banner.getByText("Contract ended for exams")).toBeVisible();
    expect(banner.getByText(/Any Owner may cancel it/)).toBeVisible();
    await user.click(banner.getByRole("button", { name: "Cancel" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Cancel this held features file?" }));
    expect(cancelled).toBe(0); // nothing is sent before the confirm
    await user.click(confirm.getByRole("button", { name: "Cancel the request" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Cancel a held features file/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(cancelled).toBe(1));
    expect(purposes).toEqual(["features.hold_cancel"]);
  });

  it("names a suspension in the held banner", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([{ ...HELD, kind: "suspend", removed: [] }]));
    const panel = await openTab(user);
    const banner = within(await panel.findByRole("region", { name: "Held features file" }));
    expect(banner.getByText(/Suspends the client/)).toBeVisible();
    expect(banner.getByText(/another Owner \(not the one who asked\) may approve it now, on the client's details/)).toBeVisible();
    expect(banner.queryByText(/always runs its full time/)).toBeNull();
  });

  it("says who approved a held suspension", async () => {
    const user = userEvent.setup();
    const approved = { ...HELD, kind: "suspend" as const, removed: [], approved_by: "second.owner@example.test", approved_at: "2026-12-08T11:35:00Z" };
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([approved]));
    const panel = await openTab(user);
    const banner = within(await panel.findByRole("region", { name: "Held features file" }));
    expect(banner.getByText("Approved by second.owner@example.test: the signer checks everything again and signs it now.")).toBeVisible();
  });

  it("shows the held banner without Cancel to someone who is not an Owner", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign", "features.manage"), serve([HELD]));
    const panel = await openTab(user);
    const banner = within(await panel.findByRole("region", { name: "Held features file" }));
    expect(banner.getByText(/Any Owner may cancel it/)).toBeVisible();
    expect(banner.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("says plainly when an Owner's cancel comes too late", async () => {
    const user = userEvent.setup();
    renderApp("/clients", { ...meWith("clients.view", "features.sign"), ...OWNER_ROLE }, serve([HELD], [], (_request, url) =>
      url.pathname === "/api/features/requests/r2/cancel/" ? apiError(409, "not_cancellable") : undefined));
    const panel = await openTab(user);
    const banner = within(await panel.findByRole("region", { name: "Held features file" }));
    await user.click(banner.getByRole("button", { name: "Cancel" }));
    const confirm = within(await screen.findByRole("alertdialog"));
    await user.click(confirm.getByRole("button", { name: "Cancel the request" }));
    expect(await confirm.findByText("The signer has already decided this request. The list has been reloaded.")).toBeVisible();
  });

  it("still says so when the reloaded list takes the banner away", async () => {
    const user = userEvent.setup();
    let decided = false;
    const said = vi.spyOn(toast, "error");
    renderApp("/clients", { ...meWith("clients.view", "features.sign"), ...OWNER_ROLE }, serve([HELD], [], (_request, url) => {
      if (url.pathname === "/api/features/requests/r2/cancel/") { decided = true; return apiError(409, "not_cancellable"); }
      return decided && url.pathname === "/api/clients/c1/features/requests/" ? Response.json({ results: [] }) : undefined;
    }));
    const panel = await openTab(user);
    const banner = within(await panel.findByRole("region", { name: "Held features file" }));
    await user.click(banner.getByRole("button", { name: "Cancel" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel the request" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(said).toHaveBeenCalledWith("The signer has already decided this request. The list has been reloaded.");
  });

  it("lists requests and files in two condensed columns each, a short key fingerprint, the package and the feature count, and no export", async () => {
    const user = userEvent.setup();
    const refused = { ...BASE, id: "r3", state: "refused" as const, refusal: "client_on_hold", decided_at: "2026-12-08T10:01:00Z" };
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([refused, HELD], [FILE]));
    const panel = await openTab(user);
    const requests = within(await panel.findByRole("table", { name: "Signing requests" }));
    expect(requests.getAllByRole("columnheader").map((cell) => cell.textContent?.trim())).toEqual(["Request", "Requested"]);
    const [, refusedRow, heldRow] = requests.getAllByRole("row");
    const refusedCells = within(refusedRow!).getAllByRole("cell");
    expect(refusedCells[0]).toHaveTextContent("Signing");
    expect(refusedCells[0]).toHaveTextContent(refusalText("client_on_hold"));
    expect(refusedCells[0]).toHaveTextContent("Decided");
    expect(refusedCells[1]).toHaveTextContent("signer@example.test");
    expect(within(refusedCells[1]!).getByText("Customer asked for the small plan")).toHaveAttribute("title", "Customer asked for the small plan");
    const heldCells = within(heldRow!).getAllByRole("cell");
    expect(within(heldCells[0]!).getByText("until 8 Dec 2026, 14:30")).toBeVisible();
    expect(heldCells[0]).toHaveTextContent("Not decided yet");
    expect(heldCells[1]).toHaveTextContent("Contract ended for exams");
    const files = within(await panel.findByRole("table", { name: "Signed files" }));
    expect(files.getAllByRole("columnheader").map((cell) => cell.textContent?.trim())).toEqual(["File", "Delivery"]);
    expect(files.getByText(`sha256:${"ab".repeat(6)}…`)).toHaveAttribute("title", FILE.signer_fingerprint);
    expect(files.getByText(/Courses only, version 2/)).toHaveTextContent("Courses only, version 2 · 2 modules");
    expect(files.getByText("Signed, not delivered")).toBeVisible();
    expect(files.getByText(/^Issued/)).toBeVisible();
    expect(files.getByText(/^Expires/)).toBeVisible();
    expect(panel.queryByRole("button", { name: /export|download|csv|copy all|print/i })).toBeNull();
    expect(panel.queryByRole("link", { name: /export|download|csv/i })).toBeNull();
  });

  it("says whether each file carries the support link, and never shows a link", async () => {
    const user = userEvent.setup();
    const withLink: FeatureFile = { ...FILE, id: "f2", version: FILE.version + 1, support_link_included: true };
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([BASE], [withLink, FILE]));
    const panel = await openTab(user);
    const files = within(await panel.findByRole("table", { name: "Signed files" }));
    const [, newer, older] = files.getAllByRole("row");
    expect(within(newer!).getByText("Support link: included")).toBeVisible();
    expect(within(older!).getByText("Support link: not included")).toBeVisible();
    expect(panel.queryByText(/chat\.whatsapp\.com/)).toBeNull();
  });

  it("shows each list whole, with no page controls, and says when one is empty", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([HELD], []));
    const panel = await openTab(user);
    expect(within(await panel.findByRole("table", { name: "Signing requests" })).getAllByRole("row")).toHaveLength(2);
    expect(within(await panel.findByRole("table", { name: "Signed files" })).getByText("No results.")).toBeVisible();
    expect(panel.queryByRole("button", { name: /page/i })).toBeNull();
  });
});

const SERVER_A = { id: "s1", label: "server-a", status: "ready", reported: null };
const SERVER_B = { id: "s2", label: "server-b", status: "ready", reported: null };
function delivery(fields: Partial<Delivery>): Delivery {
  return {
    id: "d1", file: "f1", server: "s1", server_label: "server-a", trigger: "manual", requested_by: "signer@example.test",
    state: "queued", result: "", installer_reason: "", reported_status: "", reported_version: null, confirmed_via: "",
    exit_status: null, lost: false, created_at: "2026-12-08T10:05:00Z", started_at: null, finished_at: null, ...fields,
  };
}

describe("Delivering the features file", () => {
  async function filesTable(user: ReturnType<typeof userEvent.setup>) {
    const panel = await openTab(user);
    return { panel, files: within(await panel.findByRole("table", { name: "Signed files" })) };
  }

  it.each([
    ["not delivered", undefined, "Not delivered", null],
    ["delivering", delivery({ state: "running", started_at: "2026-12-08T10:05:01Z" }), "Delivering", null],
    ["confirmed", delivery({ state: "confirmed", result: "installed", reported_version: 1765190000, confirmed_via: "installer" }), "Confirmed version 8 Dec 2025, 12:33", null],
    ["refused by the installer", delivery({ state: "refused", result: "installer_refused", installer_reason: "below_floor" }), "Refused", deliveryText("installer_refused")],
    ["refused for a known reason, in words", delivery({ state: "refused", result: "installer_refused", installer_reason: "older_version" }), "Refused", "The server already accepted a newer version."],
    ["unknown", delivery({ state: "unknown", result: "lost", lost: true }), "Unknown", deliveryText("lost")],
    ["a server that cannot receive yet", delivery({ state: "refused", result: "server_cannot_receive_features", exit_status: 126 }), "Server cannot receive yet",
      "This server cannot receive features files yet: the platform's installer is not on it."],
  ] as [string, Delivery | undefined, string, string | null][])("shows %s per server", async (_name, row, label, detail) => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([], [FILE], undefined, { ...NO_DELIVERIES, servers: [SERVER_A], results: row ? [row] : [] }));
    const { files } = await filesTable(user);
    const cell = within(await files.findByLabelText("Delivery to server-a"));
    expect(cell.getByText(label)).toBeVisible();
    if (detail) expect(cell.getByText(new RegExp(detail.slice(0, 30)))).toBeVisible();
    if (row?.installer_reason === "older_version") expect(cell.queryByText("older_version")).toBeNull();
    else if (row?.installer_reason) expect(cell.getByText("below_floor").tagName).toBe("CODE");
  });

  it("shows the confirmed file's days left and what each server reports, and that there is none when none is confirmed", async () => {
    const user = userEvent.setup();
    const reporting = { ...SERVER_A, reported: { version: 1765190000, valid: true, expires_at: "2027-01-07T10:00:00Z", days_left: 30, suspended: null } };
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([], [FILE], undefined, {
      servers: [reporting, SERVER_B], results: [],
      confirmed: { file: "f0", version: 1765000000, expires_at: "2026-12-16T10:00:00Z", days_left: 8 },
    }));
    const { panel, files } = await filesTable(user);
    const summary = await panel.findByLabelText("Confirmed file");
    expect(summary).toHaveTextContent("version 6 Dec 2025, 07:46, 8 days left (expires 16 Dec 2026, 12:00, Cairo time)");
    const reports = within(panel.getByRole("list", { name: "What the servers report" }));
    expect(reports.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["server-a reports version 8 Dec 2025, 12:33, 30 days left."]);
    expect(files.getByLabelText("Delivery to server-b")).toHaveTextContent("Not delivered");
  });

  it("says when no file is confirmed yet", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([], [FILE]));
    const panel = await openTab(user);
    expect(await panel.findByText("No features file is confirmed on this client's servers yet.")).toBeVisible();
  });

  it("delivers the newest signed file with a fresh code, to the servers that have not confirmed it", async () => {
    const user = userEvent.setup();
    const purposes: string[] = [];
    let proven = false;
    let deliveries: Deliveries = {
      ...NO_DELIVERIES, servers: [SERVER_A, SERVER_B],
      results: [delivery({ id: "d0", server: "s2", server_label: "server-b", state: "confirmed", result: "installed", reported_version: FILE.version })],
    };
    const { fetch } = renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [FILE], async (request, url) => {
      if (url.pathname === "/api/clients/c1/features/deliveries/") return Response.json(deliveries);
    if (url.pathname === "/api/clients/c1/features/mac-rotation/" && request.method === "GET") return Response.json({ results: [] });
      if (url.pathname === "/api/auth/step-up/") {
        purposes.push(((await request.json()) as { purpose: string }).purpose);
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/features/files/f1/deliver/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.deliver" });
        const row = delivery({ id: "d2" });
        deliveries = { ...deliveries, results: [row, ...deliveries.results] };
        return Response.json({ results: [row] }, { status: 202 });
      }
      return undefined;
    }));
    const { panel } = await filesTable(user);
    await user.click(await panel.findByRole("button", { name: "Deliver" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Deliver version 8 Dec 2025, 12:33 to the servers of Client A" }));
    expect(dialog.getByRole("list", { name: "Servers" })).toHaveTextContent("server-a");
    expect(dialog.getByRole("list", { name: "Servers" })).not.toHaveTextContent("server-b"); // confirmed already
    await user.click(dialog.getByRole("button", { name: "Deliver" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Deliver a features file to a client's servers/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Deliver version/ })).toBeNull());
    expect(purposes).toEqual(["features.deliver"]);
    expect(requestsOf(fetch).filter((line) => line.includes("/deliver/"))).toEqual(["POST /api/features/files/f1/deliver/", "POST /api/features/files/f1/deliver/"]);
    // the list is read again after the delivery (the row element may be replaced, so it is looked up each time)
    await waitFor(() => expect(within(panel.getByLabelText("Delivery to server-a")).getByText("Delivering")).toBeVisible(), { timeout: 4000 });
    expect(panel.queryByRole("button", { name: "Deliver" })).toBeNull(); // one delivery at a time
  });

  it("shows a pre-check refusal in the dialog", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [FILE], (_request, url) =>
      url.pathname === "/api/features/files/f1/deliver/" ? apiError(409, "host_hold", { detail: "The server is in its 1-hour hold." }) : undefined,
    { ...NO_DELIVERIES, servers: [SERVER_A] }));
    const { panel } = await filesTable(user);
    await user.click(await panel.findByRole("button", { name: "Deliver" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Deliver version/ }));
    await user.click(dialog.getByRole("button", { name: "Deliver" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("The server is in its 1-hour hold after a change of address or host key.");
    expect(screen.getByRole("dialog", { name: /Deliver version/ })).toBeVisible();
  });

  it.each([
    ["without features.sign", meWith("clients.view", "features.manage"), FILE, false],
    ["for a rotation's file", meWith("clients.view", "features.sign"), { ...FILE, rotation: true }, false],
    ["for a superseded file", meWith("clients.view", "features.sign"), { ...FILE, state: "superseded" as const }, false],
    ["for a confirmed file", meWith("clients.view", "features.sign"), { ...FILE, state: "confirmed" as const }, false],
  ])("offers no Deliver button %s", async (_name, me, file) => {
    const user = userEvent.setup();
    renderApp("/clients", me, serve([], [file], undefined, { ...NO_DELIVERIES, servers: [SERVER_A] }));
    const { panel } = await filesTable(user);
    await panel.findByLabelText(file.rotation ? "Confirmed file" : "Delivery to server-a");
    expect(panel.queryByRole("button", { name: "Deliver" })).toBeNull();
  });

  it("offers no Deliver button for an archived client", async () => {
    const user = userEvent.setup();
    const archived = { ...CLIENT, status: "archived" };
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [FILE], (_request, url) =>
      url.pathname === "/api/clients/c1/" ? Response.json(archived) : url.pathname === "/api/clients/" ? Response.json(page([archived])) : undefined,
    { ...NO_DELIVERIES, servers: [SERVER_A] }));
    const { files, panel } = await filesTable(user);
    expect(await files.findByText("Not delivered")).toBeVisible();
    expect(panel.queryByRole("button", { name: "Deliver" })).toBeNull();
  });

  it("offers no Deliver button with no server in service", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([], [FILE]));
    const { files, panel } = await filesTable(user);
    expect(await files.findByText("No server in service.")).toBeVisible();
    expect(panel.queryByRole("button", { name: "Deliver" })).toBeNull();
  });
});

describe("Step-up labels", () => {
  it("names the signer and delivery purposes", () => {
    expect(STEP_UP_LABELS["features.sign"]).toBe("Sign a features file");
    expect(STEP_UP_LABELS["features.hold_cancel"]).toBe("Cancel a held features file");
    expect(STEP_UP_LABELS["features.deliver"]).toBe("Deliver a features file to a client's servers");
  });
});

// GAP 7: the move from the Mac key. Made-up fingerprints and bytes; the server checks everything again.
const MAC_FP = `sha256:${"0a".repeat(32)}`;
const PANEL_FP = `sha256:${"0b".repeat(32)}`;
const UPLOAD = '{\n  "format": "edtech-features-rotation/1",\n  "payload": "made-up",\n  "signature": "made-up"\n}\n';
const CHECKED: MacRotationCheck = {
  old_fingerprint: MAC_FP, new_fingerprint: PANEL_FP, issued_at: "2026-12-08T10:00:00Z", expires_at: "2026-12-15T10:00:00Z",
  sha256: "c".repeat(64), features: ["interactive_questions", "lecture_chapters"], hold_minutes: 60,
};
const ROTATION: MacRotation = {
  id: "m1", client: "c1", request: "r9", file: "f1", uploaded_by: "owner@example.test", old_fingerprint: MAC_FP,
  new_fingerprint: PANEL_FP, issued_at: "2026-12-08T10:00:00Z", expires_at: "2026-12-15T10:00:00Z", sha256: "c".repeat(64),
  state: "delivered", confirmed_at: null, created_at: "2026-12-08T10:00:00Z",
};
const OWNER_SIGNER = { ...meWith("clients.view", "features.sign"), ...OWNER_ROLE };

async function openMoveDialog(user: ReturnType<typeof userEvent.setup>) {
  const panel = await openTab(user);
  await user.click(await panel.findByRole("button", { name: "Move to the panel's key" }));
  return within(await screen.findByRole("dialog", { name: "Move Client A to the panel's key" }));
}

describe("Moving a client to the panel's key (GAP 7)", () => {
  it("is offered only to an Owner with features.sign", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "features.sign"), serve([]));
    const panel = await openTab(user);
    expect(await panel.findByRole("button", { name: "Sign features file" })).toBeVisible();
    expect(panel.queryByRole("button", { name: "Move to the panel's key" })).toBeNull();
  });

  it("is not offered once a panel-signed file was confirmed", async () => {
    const user = userEvent.setup();
    renderApp("/clients", OWNER_SIGNER, serve([], [{ ...FILE, state: "confirmed" }]));
    const panel = await openTab(user);
    expect(await panel.findByRole("button", { name: "Sign features file" })).toBeVisible();
    expect(panel.queryByRole("button", { name: "Move to the panel's key" })).toBeNull();
  });

  it("checks the upload, shows what it says, and asks with a reason and a fresh code for features.mac_rotation", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const purposes: string[] = [];
    let proven = false;
    renderApp("/clients", OWNER_SIGNER, serve([], [], async (request, url) => {
      if (url.pathname === "/api/clients/c1/features/mac-rotation/check/") {
        bodies.push(await request.json());
        return Response.json(CHECKED);
      }
      if (url.pathname === "/api/auth/step-up/") {
        purposes.push(((await request.json()) as { purpose: string }).purpose);
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/features/mac-rotation/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.mac_rotation" });
        bodies.push(await request.json());
        return Response.json({ ...ROTATION, state: "held", file: null }, { status: 202 });
      }
      return undefined;
    }));
    const dialog = await openMoveDialog(user);
    expect(dialog.queryByRole("button", { name: "Ask the signer" })).toBeNull(); // nothing to ask before a check
    expect(dialog.getByRole("button", { name: "Choose the rotation file" })).toBeVisible();
    const picker = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    await user.upload(picker, new File([UPLOAD], "rotation.json", { type: "application/json" }));
    await waitFor(() => expect(dialog.getByLabelText("Or paste it")).toHaveValue(UPLOAD));
    await user.click(dialog.getByRole("button", { name: "Check the file" }));
    const summary = within(await dialog.findByLabelText("What the rotation says"));
    expect(summary.getByText("c".repeat(64))).toBeVisible();
    expect(summary.getByText(MAC_FP)).toBeVisible();
    expect(summary.getByText(PANEL_FP)).toBeVisible();
    expect(summary.getByText(/Every module ON/)).toBeVisible();
    const send = dialog.getByRole("button", { name: "Ask the signer" });
    expect(send).toBeDisabled();
    await user.type(dialog.getByLabelText("Reason"), "Deploy day");
    await user.click(send);
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Move a client from the Mac key to the panel's key/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Move Client A/ })).toBeNull());
    expect(purposes).toEqual(["features.mac_rotation"]);
    expect(bodies).toEqual([{ rotation: UPLOAD }, { rotation: UPLOAD, reason: "Deploy day" }]); // the bytes as read, never trimmed
  });

  it.each(["bad_signature", "not_panel_key", "wrong_client", "expired", "already_uploaded"])("says why %s is refused, in words", async (code) => {
    const user = userEvent.setup();
    renderApp("/clients", OWNER_SIGNER, serve([], [], (_request, url) =>
      url.pathname === "/api/clients/c1/features/mac-rotation/check/" ? apiError(400, code) : undefined));
    const dialog = await openMoveDialog(user);
    await user.type(dialog.getByLabelText("Or paste it"), "x");
    await user.click(dialog.getByRole("button", { name: "Check the file" }));
    expect(await dialog.findByText(macRotationText(code))).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Ask the signer" })).toBeNull();
  });

  it("shows the move's state and how many servers confirmed it, to every reader", async () => {
    const user = userEvent.setup();
    const deliveries: Deliveries = {
      servers: [{ id: "s1", label: "app-1", status: "ready", reported: null }, { id: "s2", label: "app-2", status: "ready", reported: null }],
      confirmed: null,
      results: [delivery({ id: "d1", file: "f1", server: "s1", server_label: "app-1", state: "confirmed", result: "rotated" })],
    };
    renderApp("/clients", meWith("clients.view", "features.manage"), serve([], [{ ...FILE, mac_rotation: "m1", state: "delivered" }], (_request, url) =>
      url.pathname === "/api/clients/c1/features/mac-rotation/" ? Response.json({ results: [ROTATION] }) : undefined, deliveries));
    const panel = await openTab(user);
    const status = within(await panel.findByRole("region", { name: "Move to the panel's key" }));
    expect(status.getByText("Being delivered")).toBeVisible();
    expect(status.getByText(/of/).textContent).toMatch(/1 of 2 servers confirmed/);
    expect(status.getByText(PANEL_FP)).toBeVisible();
  });

  it("names the step-up purpose", () => {
    expect(STEP_UP_LABELS["features.mac_rotation"]).toBe("Move a client from the Mac key to the panel's key");
  });
});

describe("A partly done move (GAP 7)", () => {
  it("says which servers keep the Mac key, and offers an ordinary file only to the others", async () => {
    const user = userEvent.setup();
    const deliveries: Deliveries = {
      servers: [{ id: "s1", label: "app-1", status: "ready", reported: null, on_mac_key: false },
        { id: "s2", label: "app-2", status: "ready", reported: null, on_mac_key: true }],
      confirmed: null,
      results: [],
    };
    renderApp("/clients", OWNER_SIGNER, serve([], [{ ...FILE, version: 1765200000 }], (_request, url) =>
      url.pathname === "/api/clients/c1/features/mac-rotation/" ? Response.json({ results: [{ ...ROTATION, state: "partial" }] }) : undefined, deliveries));
    const panel = await openTab(user);
    const status = within(await panel.findByRole("region", { name: "Move to the panel's key" }));
    expect(status.getByText("Partly done: some servers still on the Mac key")).toBeVisible();
    expect(panel.getByRole("button", { name: "Move to the panel's key" })).toBeVisible(); // a new rotation for app-2
    await user.click(panel.getByRole("button", { name: "Deliver" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Deliver version 8 Dec 2025, 15:20/ }));
    expect(dialog.getByText("app-1")).toBeVisible();
    expect(dialog.queryByText("app-2")).toBeNull();
  });
});
