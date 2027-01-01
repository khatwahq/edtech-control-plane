import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Catalog, ClientPackage, Package } from "@/features/packages/packagesApi";
import type { Deliveries, Delivery, FeatureFile, SigningRequest } from "@/features/packages/signerApi";
import type { ClientDetail } from "../fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const feature = (key: string, label: string, description: string) =>
  ({ key, label, description, requires: [], released: true, control: false, core: false, gated_since: "", choosable: true });
const CATALOG: Catalog = {
  platform_source: "", platform_commit: "",
  features: [
    feature("interactive_questions", "Interactive questions", "Questions in videos."),
    feature("exams", "Exams and quizzes", "Exams."),
    feature("reports", "Reports", "The staff Reports page."),
  ],
};
const COURSES: Package = {
  id: "p1", name: "Courses only", description: "", features: ["interactive_questions"], archived: false, archived_at: null,
  version: 2, updated_at: "2026-12-07T10:00:00Z", clients: 1, outdated: 0,
};
const CHOSEN: ClientPackage = {
  client: "c1", version: 3, delivered: false, note: "",
  chosen_package: {
    package: { id: "p1", name: "Courses only", version: 2, archived: false }, package_version: 2, custom: false, outdated: false, matches_package: true,
    features: ["interactive_questions"], reason: "Small plan", chosen_at: "2026-12-06T10:00:00Z",
  },
};
const FILE: FeatureFile = {
  id: "f1", client: "c1", version: 1765190000, issued_at: "2026-12-08T10:00:00Z", expires_at: "2027-01-07T10:00:00Z",
  enabled: ["interactive_questions"], package: "p1", package_name: "Courses only", package_version: 2,
  request: "r1", sha256: "0".repeat(64), state: "delivered", signer_fingerprint: `sha256:${"ab".repeat(32)}`, rotation: false, mac_rotation: null,
  support_link_included: false, created_at: "2026-12-08T10:00:00Z",
};
const SERVER = { id: "s1", label: "server-a", status: "ready", reported: null };
const delivery = (fields: Partial<Delivery>): Delivery => ({
  id: "d1", file: "f1", server: "s1", server_label: "server-a", trigger: "manual", requested_by: "signer@example.test",
  state: "confirmed", result: "installed", installer_reason: "", reported_status: "", reported_version: FILE.version, confirmed_via: "installer",
  exit_status: null, lost: false, created_at: "2026-12-08T10:05:00Z", started_at: null, finished_at: null, ...fields,
});
const LIVE: Deliveries = {
  servers: [SERVER], results: [delivery({})], confirmed: { file: "f1", version: FILE.version, expires_at: FILE.expires_at, days_left: 30 },
};
const HELD: SigningRequest = {
  id: "r2", client: "c1", kind: "sign", features: [], package: "p1", package_version: 2, reason: "Contract ended", requested_by: "a@example.test",
  state: "held", risky: true, hold_started_at: "2026-12-08T11:30:00Z", hold_ends_at: "2026-12-08T12:30:00Z", removed: ["exams"],
  approved_by: null, approved_at: null, refusal: "", decided_at: null, created_at: "2026-12-08T10:00:00Z",
};
const OWNER = { roles: [{ id: "r0", name: "Owner", is_system: true }] };
const MANAGER = meWith("clients.view", "features.manage", "features.sign");

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;
function serve(opts: { files?: FeatureFile[]; deliveries?: Deliveries; requests?: SigningRequest[]; chosen?: ClientPackage } = {}, extra: Handler = () => undefined): Handler {
  return async (request, url) => {
    const answer = await extra(request, url);
    if (answer) return answer;
    const chosen = opts.chosen ?? CHOSEN;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([CLIENT]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/clients/c1/package/" && request.method === "GET") return Response.json(chosen);
    if (url.pathname === "/api/clients/c1/features/sign/" && request.method === "GET") return Response.json(chosen);
    if (url.pathname === "/api/clients/c1/features/requests/") return Response.json({ results: opts.requests ?? [] });
    if (url.pathname === "/api/clients/c1/features/files/") return Response.json({ results: opts.files ?? [FILE] });
    if (url.pathname === "/api/clients/c1/features/deliveries/") return Response.json(opts.deliveries ?? LIVE);
    if (url.pathname === "/api/clients/c1/features/mac-rotation/") return Response.json({ results: [] });
    if (url.pathname === "/api/clients/c1/features/powered-by/" && request.method === "GET") return Response.json({ client: "c1", powered_by_khatwa: true, version: 1 });
    if (url.pathname === "/api/features/catalog/") return Response.json(CATALOG);
    if (url.pathname === "/api/features/packages/") return Response.json({ results: [COURSES, { ...COURSES, id: "p2", name: "Everything", features: ["interactive_questions", "exams", "reports"] }] });
    return undefined;
  };
}
const URL_FEATURES = "/clients/c1?tab=features";
/** The plan select once the packages are in (it is disabled until then). */
async function planSelect() {
  const plan = await screen.findByRole("combobox", { name: "Plan" });
  await waitFor(() => expect(plan).toBeEnabled());
  return plan;
}

describe("Client hub Features tab", () => {
  it("shows the board: plan, modules with their badges, Right now and what you see after Apply; Add a module and a disabled Try again", async () => {
    renderApp(URL_FEATURES, MANAGER, serve());
    expect(await screen.findByRole("heading", { name: "Plan and modules" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Right now" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "What you see after Apply" })).toBeVisible();
    expect(await planSelect()).toHaveTextContent("Courses only");
    expect(screen.getByRole("switch", { name: "Interactive questions" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Exams and quizzes" })).not.toBeChecked();
    expect(screen.getAllByText("In plan")).toHaveLength(1);
    expect(screen.getAllByText("Not in plan")).toHaveLength(2);
    expect(screen.queryByText("Extra for this client")).toBeNull();
    const now = within(screen.getByRole("heading", { name: "Right now" }).closest("section")!);
    expect(await now.findByText("Live on the server")).toBeVisible();
    expect(now.getByText("Courses only")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add a module" })).toBeEnabled();
    expect(within(screen.getByRole("heading", { name: "What you see after Apply" }).closest("section")!).getByRole("button", { name: "Try again" })).toBeDisabled();
    // nothing differs from what is delivered: no bar
    expect(screen.queryByText("Changes not applied yet")).toBeNull();
  });

  it.each(["/api/clients/c1/package/", "/api/features/catalog/", "/api/features/packages/"])("the plan card says when %s did not load, and Try again brings it", async (path) => {
    let down = true;
    renderApp(URL_FEATURES, MANAGER, serve({}, (_request, url) => (down && url.pathname === path ? apiError(500, "boom") : undefined)));
    const card = within((await screen.findByRole("heading", { name: "Plan and modules" })).closest("section")!);
    const again = await card.findByRole("button", { name: "Try again" });
    expect(card.queryByRole("combobox")).toBeNull();
    down = false;
    await userEvent.click(again);
    expect(await planSelect()).toHaveTextContent("Courses only");
  });

  it("the plan card shows it is loading, not an empty Choose a package", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({}, (_request, url) => (url.pathname === "/api/clients/c1/package/" ? new Promise<Response>(() => undefined) : undefined)));
    const card = within((await screen.findByRole("heading", { name: "Plan and modules" })).closest("section")!);
    expect(await card.findByRole("status", { name: "Loading" })).toBeVisible();
    expect(card.queryByText("Choose a package")).toBeNull();
  });

  it("Right now says when the deliveries did not load, never Not applied yet", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({}, (_request, url) => (url.pathname.endsWith("/features/deliveries/") ? apiError(500, "boom") : undefined)));
    const now = within((await screen.findByRole("heading", { name: "Right now" })).closest("section")!);
    expect(await now.findByRole("button", { name: "Try again" })).toBeVisible();
    expect(now.queryByText("Not applied yet")).toBeNull();
  });

  it("a person with features.sign only sees the plan read only and no Technical details", async () => {
    renderApp(URL_FEATURES, meWith("clients.view", "features.sign"), serve());
    const plan = await screen.findByRole("combobox", { name: "Plan" });
    await waitFor(() => expect(plan).toHaveTextContent("Courses only"));
    expect(plan).toBeDisabled();
    expect(screen.getByRole("switch", { name: "interactive_questions" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Technical details/ })).toBeNull();
    expect(screen.queryByText("Changes not applied yet")).toBeNull();
  });

  it("a change shows the bar; Discard puts the choice back", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve());
    await chooseOption(user, await planSelect(), "Everything");
    expect(await screen.findByText("Changes not applied yet")).toBeVisible();
    expect(screen.getByRole("switch", { name: "Exams and quizzes" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Apply" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Discard" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.queryByText("Changes not applied yet")).toBeNull();
    expect(screen.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Courses only");
    expect(screen.getByRole("switch", { name: "Exams and quizzes" })).not.toBeChecked();
  });

  it("Add a module lists the modules that are off and switches the picked one on", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve());
    await waitFor(() => expect(screen.getByRole("button", { name: "Add a module" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Add a module" }));
    const menu = within(await screen.findByRole("menu"));
    expect(menu.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Exams and quizzes", "Reports"]);
    await user.click(menu.getByRole("menuitem", { name: "Reports" }));
    expect(screen.getByRole("switch", { name: "Reports" })).toBeChecked();
    expect(await screen.findByText("Changes not applied yet")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.getByRole("switch", { name: "Reports" })).not.toBeChecked();
  });

  it("Add a module is disabled without features.manage", async () => {
    renderApp(URL_FEATURES, meWith("clients.view", "features.sign"), serve());
    expect(await screen.findByRole("button", { name: "Add a module" })).toBeDisabled();
  });

  it("a module switched on outside the plan is Extra for this client", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve());
    await user.click(await screen.findByRole("switch", { name: "Exams and quizzes" }));
    expect(await screen.findByText("Extra for this client")).toBeVisible();
    expect(screen.getByText("Changes not applied yet")).toBeVisible();
  });

  it("Apply records the choice with a reason and a fresh code, then goes on to the signer", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let proven = false;
    renderApp(URL_FEATURES, MANAGER, serve({}, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
      if (url.pathname === "/api/clients/c1/package/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.manage" });
        bodies.push(await request.json());
        return Response.json(CHOSEN);
      }
      return undefined;
    }));
    await chooseOption(user, await planSelect(), "Everything");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    await user.type(dialog.getByLabelText("Reason"), "Upgrade");
    await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    expect(await within(await screen.findByRole("dialog", { name: "Apply" })).findByRole("button", { name: "Ask the signer to sign" })).toBeVisible();
    expect(bodies).toEqual([{ version: 3, reason: "Upgrade", package: "p2" }]);
  });

  describe("a package edited through Manage this list", () => {
    const EVERYTHING: Package = { ...COURSES, id: "p2", name: "Everything", features: ["interactive_questions", "exams", "reports"] };
    /** The tab with "Everything" picked; `edit` changes the packages in the other tab, then comes back. */
    async function picked() {
      const user = userEvent.setup();
      const bodies: unknown[] = [];
      let packages = [COURSES, EVERYTHING];
      renderApp(URL_FEATURES, MANAGER, serve({}, async (request, url) => {
        if (url.pathname === "/api/features/packages/") return Response.json({ results: packages });
        if (url.pathname !== "/api/clients/c1/package/" || request.method !== "POST") return undefined;
        bodies.push(await request.json());
        return Response.json(CHOSEN);
      }));
      await chooseOption(user, await planSelect(), "Everything");
      const edit = (next: Package[]) => {
        const link = screen.getByRole("link", { name: "Manage this list: Packages" });
        link.addEventListener("click", (event) => event.preventDefault(), { once: true }); // jsdom opens no tab
        fireEvent.click(link);
        packages = next;
        fireEvent.focus(window);
      };
      const record = async () => {
        await user.click(screen.getByRole("button", { name: "Apply" }));
        const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
        await user.type(dialog.getByLabelText("Reason"), "Upgrade");
        await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
        await waitFor(() => expect(bodies).toHaveLength(1));
        return bodies[0];
      };
      return { user, edit, record };
    }
    const reports = () => screen.getByRole("switch", { name: "Reports" });
    const EDITED = { ...EVERYTHING, version: 3, features: ["interactive_questions", "exams"] };

    it("the switches follow it when none was changed by hand, and the package is what is recorded", async () => {
      const { edit, record } = await picked();
      expect(reports()).toBeChecked();
      edit([COURSES, EDITED]);
      await waitFor(() => expect(reports()).not.toBeChecked());
      expect(screen.getByRole("switch", { name: "Exams and quizzes" })).toBeChecked();
      expect(screen.queryByRole("button", { name: "Pick it again" })).toBeNull();
      expect(await record()).toEqual({ version: 3, reason: "Upgrade", package: "p2" });
    });

    it("a set changed by hand stays, says the package changed, and is what is recorded", async () => {
      const { user, edit, record } = await picked();
      await user.click(screen.getByRole("switch", { name: "Exams and quizzes" }));
      edit([COURSES, EDITED]);
      expect(await screen.findByText(/The package Everything changed while you were choosing/)).toBeVisible();
      expect(reports()).toBeChecked();
      expect(await record()).toEqual({ version: 3, reason: "Upgrade", features: ["interactive_questions", "reports"] });
    });

    it("Pick it again takes the package as it is now", async () => {
      const { user, edit } = await picked();
      await user.click(screen.getByRole("switch", { name: "Exams and quizzes" }));
      edit([COURSES, EDITED]);
      await user.click(await screen.findByRole("button", { name: "Pick it again" }));
      expect(await planSelect()).toHaveTextContent("Everything");
      expect(reports()).not.toBeChecked();
      expect(screen.getByRole("switch", { name: "Exams and quizzes" })).toBeChecked();
      expect(screen.queryByText(/changed while you were choosing/)).toBeNull();
    });

    it("one that is not offered any more cannot be recorded", async () => {
      const { edit } = await picked();
      edit([COURSES]);
      expect(await screen.findByText("The package Everything is not offered any more. Pick another one.")).toBeVisible();
      expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
    });
  });

  it("Powered by Khatwa: the switch asks for a reason and a fresh code, then says it applies with the next signed file", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let proven = false;
    renderApp(URL_FEATURES, meWith("clients.view", "features.sign"), serve({}, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
      if (url.pathname === "/api/clients/c1/features/powered-by/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.sign" });
        bodies.push(await request.json());
        return Response.json({ client: "c1", powered_by_khatwa: false, version: 2 });
      }
      return undefined;
    }));
    const toggle = await screen.findByRole("switch", { name: "Show Powered by Khatwa on this client's platform" });
    await waitFor(() => expect(toggle).toBeChecked());
    expect(screen.getByText(/Applies with the next signed file/)).toBeVisible();
    await user.click(toggle);
    const dialog = within(await screen.findByRole("dialog", { name: "Hide Powered by Khatwa" }));
    expect(dialog.getByRole("button", { name: "Confirm" })).toBeDisabled(); // no reason yet
    await user.type(dialog.getByLabelText("Reason"), "Agreed with the client");
    await user.click(dialog.getByRole("button", { name: "Confirm" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(bodies).toEqual([{ powered_by_khatwa: false, reason: "Agreed with the client", version: 1 }]));
  });

  it("Powered by Khatwa is hidden, and never asked for, without features.sign", async () => {
    const asked: string[] = [];
    renderApp(URL_FEATURES, meWith("clients.view", "features.manage"), serve({}, (_request, url) => { if (url.pathname.includes("powered-by")) asked.push(url.pathname); return undefined; }));
    await screen.findByRole("heading", { name: "Plan and modules" });
    expect(screen.queryByText("Powered by Khatwa")).toBeNull();
    expect(asked).toEqual([]);
  });

  it("a chosen set the newest file does not carry shows the bar for features.sign; Apply asks the signer", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, meWith("clients.view", "features.sign"), serve({ files: [{ ...FILE, enabled: [] }] }));
    expect(await screen.findByText("Changes not applied yet")).toBeVisible();
    expect(screen.getByRole("button", { name: "Discard" })).toBeDisabled(); // nothing local to discard
    await user.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByRole("button", { name: "Ask the signer to sign" })).toBeVisible();
  });

  it("without features.sign there is no Apply for a chosen set that is only unsigned", async () => {
    renderApp(URL_FEATURES, meWith("clients.view", "features.manage"), serve({ files: [{ ...FILE, enabled: [] }] }));
    await screen.findByRole("combobox", { name: "Plan" });
    await waitFor(() => expect(screen.getByRole("switch", { name: "Interactive questions" })).toBeChecked());
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();
  });

  it("never calls a delivery without an answer a failure: the file may be on the server", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({ deliveries: { ...LIVE, results: [delivery({ state: "unknown", result: "lost" })] } }));
    const now = within((await screen.findByRole("heading", { name: "Right now" })).closest("section")!);
    expect(await now.findByText("Not known if it was applied")).toBeVisible();
    expect(now.queryByText("Could not apply")).toBeNull();
    expect(screen.getByText("No clear answer came from the server. It may have been applied.")).toBeVisible();
  });

  it("says so when the delivery failed, with the reason and a Try again that delivers", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({
      deliveries: { ...LIVE, results: [delivery({ state: "refused", result: "installer_refused" })] },
    }));
    const now = within((await screen.findByRole("heading", { name: "Right now" })).closest("section")!);
    expect(await now.findByText("Could not apply")).toBeVisible();
    const after = within(screen.getByRole("heading", { name: "What you see after Apply" }).closest("section")!);
    expect(after.getByText("The server's installer refused the file.")).toBeVisible();
    expect(after.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("says Applying while a delivery runs, and a held request shows its banner", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({
      deliveries: { ...LIVE, results: [delivery({ state: "running", result: "" })] }, requests: [HELD],
    }));
    expect(await screen.findByRole("region", { name: "Held features file" })).toBeVisible();
    const now = within((await screen.findByRole("heading", { name: "Right now" })).closest("section")!);
    expect(await now.findByText("Held")).toBeVisible();
  });

  it.each<[string, SigningRequest["kind"], boolean]>([
    ["a file that removes a module", "sign", true],
    ["a suspension", "suspend", true],
    ["a move to the panel's key", "mac_rotation", true],
    ["a key rotation, which a person sends", "rotation", false],
  ])("a held request says what happens if nobody acts: %s", async (_name, kind, byItself) => {
    renderApp(URL_FEATURES, MANAGER, serve({ requests: [{ ...HELD, kind }] }));
    const after = within((await screen.findByRole("heading", { name: "What you see after Apply" })).closest("section")!);
    expect(await after.findByText(/^On hold\./)).toHaveTextContent(byItself
      ? "On hold. If no Owner cancels it, it is signed when the hold ends and sent to the server by itself."
      : "On hold. Any Owner can cancel it before it is signed.");
    const banner = within(screen.getByRole("region", { name: "Held features file" }));
    expect(banner.queryAllByText(/sent to the client's server by itself/)).toHaveLength(byItself ? 1 : 0);
  });

  it.each(["sign", "suspend"] as const)("a held %s of a client with no server is signed, and nothing says it is sent", async (kind) => {
    renderApp(URL_FEATURES, MANAGER, serve({ deliveries: { servers: [], confirmed: null, results: [] }, requests: [{ ...HELD, kind }] }));
    const banner = within(await screen.findByRole("region", { name: "Held features file" }));
    expect(await banner.findByText("If nobody cancels it, it is then signed. Cancel it before that if it is not wanted.")).toBeVisible();
    const after = within(screen.getByRole("heading", { name: "What you see after Apply" }).closest("section")!);
    expect(await after.findByText("On hold. If no Owner cancels it, it is signed when the hold ends.")).toBeVisible();
    expect(screen.queryByText(/by itself/)).toBeNull();
  });

  it.each(["sign", "rotation"] as const)("in Arabic a %s on hold is محجوز, never the word of a suspended client", async (kind) => {
    renderApp(URL_FEATURES, { ...MANAGER, language: "ar" }, serve({ requests: [{ ...HELD, kind }] }));
    expect((await screen.findAllByText("محجوز")).length).toBeGreaterThan(0);
    expect(screen.getByText(/^محجوز\. /)).toBeVisible();
    expect(document.body).not.toHaveTextContent("موقوف");
  });

  const HELD_FIRST = "It is held for at least 60 minutes before it is signed. Any Owner can cancel it in that time.";
  it.each<[SigningRequest["kind"], string]>([
    ["sign", "The signer picks this up in a moment. If it takes a module away, it is held for at least 60 minutes first."],
    ["mac_rotation", HELD_FIRST],
    ["rotation", HELD_FIRST],
    ["suspend", "It is held for at least 15 minutes before it is signed, unless another Owner approves it sooner. Any Owner can cancel it in that time."],
    ["unsuspend", "The signer will sign this in a moment."],
    ["renewal", "The signer will sign this in a moment."],
  ])("a %s request that the signer has not seen yet says what comes next", async (kind, text) => {
    renderApp(URL_FEATURES, MANAGER, serve({ requests: [{ ...HELD, kind, state: "pending", risky: null, hold_started_at: null, hold_ends_at: null, removed: null }] }));
    expect(await screen.findByText(text)).toBeVisible();
  });

  it("a client on an older version of its package: Apply records the package's current version", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const chosen = CHOSEN.chosen_package!;
    const older: ClientPackage = { ...CHOSEN, chosen_package: { ...chosen, package: { ...chosen.package!, version: chosen.package_version! + 1 }, outdated: true } };
    renderApp(URL_FEATURES, meWith("clients.view", "features.manage"), serve({ chosen: older }, async (request, url) => {
      if (url.pathname !== "/api/clients/c1/package/reapply/") return undefined;
      bodies.push(await request.json());
      return Response.json(CHOSEN);
    }));
    await planSelect();
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    await user.type(dialog.getByLabelText("Reason"), "Moved to the new version");
    await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
    await waitFor(() => expect(bodies).toEqual([{ version: CHOSEN.version, reason: "Moved to the new version" }]));
  });

  it("Technical details is for an Owner: it opens the signing details", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, { ...MANAGER, ...OWNER }, serve());
    const toggle = await screen.findByRole("button", { name: /Technical details/ });
    expect(screen.queryByRole("heading", { name: "Signed files" })).toBeNull();
    await user.click(toggle);
    expect(await screen.findByRole("heading", { name: "Signed files" })).toBeVisible();
  });
});

/** A client moved to the panel's key: its file is confirmed, and no package was ever chosen for it. */
const NOTHING_CHOSEN: ClientPackage = { ...CHOSEN, chosen_package: null };
const RUNS_TWO: FeatureFile = { ...FILE, package: null, package_name: null, package_version: null, enabled: ["interactive_questions", "exams", "suspended_mode"] };
const planCard = async () => within((await screen.findByRole("heading", { name: "Plan and modules" })).closest("section")!);
const NOT_KNOWN = /What runs on this client's servers now is not known/;

describe("Client hub Features tab, no package chosen", () => {
  it("the switches start from what the server runs: nothing is Not in plan, and nothing waits for Apply", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files: [RUNS_TWO] }));
    const card = await planCard();
    expect(await card.findByRole("switch", { name: "Interactive questions" })).toBeChecked();
    expect(card.getByRole("switch", { name: "Exams and quizzes" })).toBeChecked();
    expect(card.getByRole("switch", { name: "Reports" })).not.toBeChecked();
    expect(card.getByText("No package is chosen for this client. The switches show what runs on the server now.")).toBeVisible();
    expect(card.queryByText("Not in plan")).toBeNull();
    expect(card.queryByText("In plan")).toBeNull();
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();
  });

  it("one more module is sent with the ones that run now, and the window takes nothing away", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files: [RUNS_TWO] }, async (request, url) => {
      if (url.pathname !== "/api/clients/c1/package/" || request.method !== "POST") return undefined;
      bodies.push(await request.json());
      return Response.json(CHOSEN);
    }));
    const reports = await screen.findByRole("switch", { name: "Reports" });
    await waitFor(() => expect(reports).toBeEnabled());
    await user.click(reports);
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    expect(dialog.queryByText(/This takes away/)).toBeNull();
    await user.type(dialog.getByLabelText("Reason"), "One more");
    await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 3, reason: "One more", features: ["interactive_questions", "exams", "reports"] }]));
  });

  it("a module switched off and on again leaves nothing to apply", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files: [RUNS_TWO] }));
    const exams = await screen.findByRole("switch", { name: "Exams and quizzes" });
    await waitFor(() => expect(exams).toBeChecked());
    await user.click(exams);
    expect(await screen.findByRole("button", { name: "Apply" })).toBeVisible();
    await user.click(screen.getByRole("switch", { name: "Exams and quizzes" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Apply" })).toBeNull());
  });

  it("a person with features.sign only sees the modules that run", async () => {
    renderApp(URL_FEATURES, meWith("clients.view", "features.sign"), serve({ chosen: NOTHING_CHOSEN, files: [RUNS_TWO] }));
    const card = await planCard();
    expect(await card.findByRole("switch", { name: "exams" })).toBeChecked();
    expect(card.getAllByRole("switch")).toHaveLength(2); // the suspension is not a module
  });

  it.each(["files", "deliveries"])("no switch looks off when the %s did not load; Try again brings what runs", async (what) => {
    const user = userEvent.setup();
    let down = true;
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files: [RUNS_TWO] }, (_request, url) => (down && url.pathname.endsWith(`/features/${what}/`) ? apiError(500, "boom") : undefined)));
    const card = await planCard();
    expect(await card.findByText(NOT_KNOWN)).toBeVisible();
    expect(card.queryByRole("switch")).toBeNull();
    expect(card.getByRole("button", { name: "Add a module" })).toBeDisabled();
    down = false;
    await user.click(card.getByRole("button", { name: "Try again" }));
    expect(await card.findByRole("switch", { name: "Exams and quizzes" })).toBeChecked();
  });

  it("no switch looks off while the files are on their way", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN }, (_request, url) => (url.pathname.endsWith("/features/files/") ? new Promise<Response>(() => undefined) : undefined)));
    const card = await planCard();
    expect(await card.findByRole("combobox", { name: "Plan" })).toBeDisabled();
    expect(card.getByRole("status", { name: "Loading" })).toBeVisible();
    expect(card.queryByRole("switch")).toBeNull();
  });

  it.each<[string, FeatureFile[], Deliveries]>([
    ["the confirmed file is not in the list", [], LIVE],
    ["a file was sent and none is confirmed", [RUNS_TWO], { ...LIVE, confirmed: null, results: [delivery({ state: "unknown", result: "" })] }],
    ["a server reports a file the panel never sent", [], { servers: [{ ...SERVER, reported: { version: 7, valid: true, expires_at: null, days_left: null, suspended: null } }], results: [], confirmed: null }],
    ["a server still trusts only the Mac key", [], { servers: [{ ...SERVER, on_mac_key: true }], results: [], confirmed: null }],
  ])("does not guess when %s: a package can be chosen, a module cannot be switched", async (_name, files, deliveries) => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files, deliveries }));
    const card = await planCard();
    expect(await card.findByText(NOT_KNOWN)).toBeVisible();
    expect(card.queryByRole("switch")).toBeNull();
    await chooseOption(user, await planSelect(), "Everything");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    expect(dialog.getByText(/this cannot say which modules it takes away/)).toBeVisible();
  });

  it("a client the panel never sent a file to works as before, and says an older file is not known here", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files: [], deliveries: { servers: [SERVER], results: [], confirmed: null } }));
    const exams = await screen.findByRole("switch", { name: "Exams and quizzes" });
    await waitFor(() => expect(exams).toBeEnabled());
    expect(exams).not.toBeChecked();
    expect(screen.queryByText("Not in plan")).toBeNull();
    expect(screen.getByText(/The panel has not sent these servers a features file yet/)).toBeVisible();
    await user.click(exams);
    // a server may run a file installed by hand: one switch makes a set of that module alone, so both places keep saying it
    expect(screen.getByText(/The panel has not sent these servers a features file yet/)).toBeVisible();
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    expect(await dialog.findByText(/this cannot say which modules it takes away/)).toBeVisible();
  });

  it("a client with no server at all says nothing of an older file, and its first set takes nothing away", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: NOTHING_CHOSEN, files: [], deliveries: { servers: [], results: [], confirmed: null } }));
    const exams = await screen.findByRole("switch", { name: "Exams and quizzes" });
    await waitFor(() => expect(exams).toBeEnabled());
    expect(exams).not.toBeChecked();
    await user.click(exams);
    expect(screen.queryByText(/features file yet/)).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    await waitFor(() => expect(dialog.queryByText(/Checking what runs/)).toBeNull());
    expect(dialog.queryByText(/takes away/)).toBeNull();
  });
});

describe("Client hub Features tab, a recorded choice that is not on the server", () => {
  const set = (features: string[]): ClientPackage => ({ ...CHOSEN, chosen_package: { ...CHOSEN.chosen_package!, package: null, package_version: null, custom: true, matches_package: false, features } });
  const ALL = ["interactive_questions", "exams", "reports"];
  const RUNS: FeatureFile = { ...FILE, package: null, package_name: null, package_version: null, enabled: ALL };
  const cancelled: SigningRequest = { ...HELD, state: "cancelled", hold_ends_at: null };
  const WARNING = "The recorded choice is not on the server. Applying it takes away: Interactive questions, Exams and quizzes.";

  it("after a cancelled request the tab names what the recorded choice takes away; going back takes nothing away and still asks for a reason", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let chosen = set(["reports"]);
    renderApp(URL_FEATURES, MANAGER, serve({ files: [RUNS], requests: [cancelled] }, async (request, url) => {
      if (url.pathname !== "/api/clients/c1/package/" && url.pathname !== "/api/clients/c1/features/sign/") return undefined;
      if (request.method === "POST") { bodies.push(await request.json()); chosen = set(ALL); }
      return Response.json(chosen);
    }));
    expect(await screen.findByText(WARNING)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Go back to what runs now" }));
    expect(bodies).toEqual([]); // the button records nothing
    expect(screen.queryByText(WARNING)).toBeNull();
    for (const name of ["Interactive questions", "Exams and quizzes", "Reports"]) expect(screen.getByRole("switch", { name })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    expect(dialog.queryByText(/This takes away/)).toBeNull();
    await user.type(dialog.getByLabelText("Reason"), "Back");
    await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 3, reason: "Back", features: ALL }]));
  });

  it("goes back to the package when the running file is that package as it is now", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ files: [{ ...RUNS, package: "p2", package_name: "Everything" }], chosen: set(["reports"]) }));
    await user.click(await screen.findByRole("button", { name: "Go back to what runs now" }));
    expect(await planSelect()).toHaveTextContent("Everything");
  });

  it("a choice that only adds modules gets no such warning", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({ files: [{ ...RUNS, enabled: ["exams"] }], chosen: set(ALL) }));
    expect(await screen.findByText("Changes not applied yet")).toBeVisible();
    expect(screen.queryByText(/The recorded choice is not on the server/)).toBeNull();
  });

  it("nor does one whose request is still undecided: the hold says it", async () => {
    renderApp(URL_FEATURES, MANAGER, serve({ files: [RUNS], chosen: set(["reports"]), requests: [HELD] }));
    expect(await screen.findByRole("region", { name: "Held features file" })).toBeVisible();
    await waitFor(() => expect(screen.getByRole("switch", { name: "Reports" })).toBeChecked());
    expect(screen.queryByText(/The recorded choice is not on the server/)).toBeNull();
  });

  it("features.sign alone reads it, without the button", async () => {
    renderApp(URL_FEATURES, meWith("clients.view", "features.sign"), serve({ files: [RUNS], chosen: set(["reports"]) }));
    expect(await screen.findByText(/The recorded choice is not on the server/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go back to what runs now" })).toBeNull();
  });

  it("is in Arabic on the Arabic panel", async () => {
    renderApp(URL_FEATURES, { ...MANAGER, language: "ar" }, serve({ files: [RUNS], chosen: set(["interactive_questions", "exams"]) }));
    expect(await screen.findByText("الاختيار المتسجّل مش على السيرفر. لو اتطبّق هيشيل: \u2068التقارير\u2069.")).toBeVisible();
    expect(screen.getByRole("button", { name: "ارجع للي شغّال دلوقتي" })).toBeVisible();
  });
});

describe("The Apply window names what it takes away", () => {
  const RUNS_ALL: FeatureFile = { ...FILE, enabled: ["interactive_questions", "exams", "reports", "old_module"] };

  it("before the code, for a client with no package, and again for the signer", async () => {
    const user = userEvent.setup();
    let chosen = NOTHING_CHOSEN;
    renderApp(URL_FEATURES, MANAGER, serve({ files: [RUNS_ALL] }, (request, url) => {
      if (url.pathname !== "/api/clients/c1/package/" && url.pathname !== "/api/clients/c1/features/sign/") return undefined;
      if (request.method === "POST") chosen = CHOSEN;
      return Response.json(chosen);
    }));
    await chooseOption(user, await planSelect(), "Courses only");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    // a module the catalog does not have any more is named by its key
    expect(dialog.getByText("This takes away: Exams and quizzes, Reports, old_module")).toBeVisible();
    await user.type(dialog.getByLabelText("Reason"), "Smaller");
    await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
    expect(await dialog.findByRole("button", { name: "Ask the signer to sign" })).toBeVisible();
    expect(dialog.getByText("This takes away: Exams and quizzes, Reports, old_module")).toBeVisible();
  });

  it("for a client with a package too, and it follows a change made in the window", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ files: [{ ...FILE, enabled: ["interactive_questions", "reports"] }] }));
    await chooseOption(user, await planSelect(), "Everything");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    expect(dialog.queryByText(/This takes away/)).toBeNull();
    await chooseOption(user, dialog.getByRole("combobox", { name: "Package" }), "Courses only (version 2)");
    expect(dialog.getByText("This takes away: Reports")).toBeVisible();
  });

  it("directly under the package and above the modules, once, and stays there while the list scrolls", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ files: [{ ...FILE, enabled: ["interactive_questions", "reports"] }], chosen: NOTHING_CHOSEN }));
    const reports = await screen.findByRole("switch", { name: "Reports" });
    await waitFor(() => expect(reports).toBeEnabled());
    await user.click(reports);
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    const [note, ...more] = await dialog.findAllByText("This takes away: Reports");
    expect(more).toEqual([]);
    const after = Node.DOCUMENT_POSITION_FOLLOWING;
    expect(dialog.getByRole("combobox", { name: "Package" }).compareDocumentPosition(note!) & after).toBeTruthy();
    expect(note!.compareDocumentPosition(dialog.getAllByRole("switch")[0]!) & after).toBeTruthy();
    expect(note!.parentElement).toHaveClass("sticky");
  });

  it("for a package's newer version that leaves a module out", async () => {
    const user = userEvent.setup();
    const chosen = CHOSEN.chosen_package!;
    const older: ClientPackage = { ...CHOSEN, chosen_package: { ...chosen, package_version: 1, outdated: true, features: ["interactive_questions", "exams"] } };
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: older, files: [{ ...FILE, enabled: ["interactive_questions", "exams"] }] }));
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    expect(await within(await screen.findByRole("dialog", { name: "Apply" })).findByText("This takes away: Exams and quizzes")).toBeVisible();
  });

  it("is in Arabic on the Arabic panel", async () => {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, { ...MANAGER, language: "ar" }, serve({ files: [{ ...FILE, enabled: ["interactive_questions", "reports"] }] }));
    const plan = await screen.findByRole("combobox", { name: "الباقة" });
    await waitFor(() => expect(plan).toBeEnabled());
    await user.click(await screen.findByRole("switch", { name: "امتحانات واختبارات" }));
    await user.click(screen.getByRole("button", { name: "طبّق" }));
    const dialog = await screen.findByRole("dialog", { name: "طبّق" });
    expect(within(dialog).getByText("ده هيشيل: \u2068التقارير\u2069")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "أكّد وسجّل" })).toBeVisible();
    // the packages' own names, and descriptions that are not the real catalog's, stay as they are
    expect(dialog.textContent!.replace(/Courses only|Everything|Questions in videos\.|Exams\.|The staff Reports page\./g, "")).not.toMatch(/[A-Za-z]{2,}/);
  });
});

describe("The Apply window compares with the newest state", () => {
  const custom = (features: string[], version = 3): ClientPackage => ({ ...CHOSEN, version, chosen_package: { ...CHOSEN.chosen_package!, package: null, package_version: null, custom: true, matches_package: false, features } });
  const NEWER: FeatureFile = { ...FILE, id: "f2", version: FILE.version + 60, enabled: ["interactive_questions", "exams"], package: null, package_name: null, package_version: null, state: "delivered", expires_at: "2099-01-01T00:00:00Z" };
  const COMING = "This takes away, from a file on its way to the server: Exams and quizzes";
  async function openWithoutExams(files: FeatureFile[], deliveries: Deliveries = LIVE) {
    const user = userEvent.setup();
    renderApp(URL_FEATURES, MANAGER, serve({ files, deliveries, chosen: custom(["interactive_questions", "exams"]) }));
    const exams = await screen.findByRole("switch", { name: "Exams and quizzes" });
    await waitFor(() => expect(exams).toBeEnabled());
    await user.click(exams);
    await user.click(screen.getByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    await waitFor(() => expect(dialog.queryByText("Checking what runs on the servers now…")).toBeNull());
    return dialog;
  }

  it.each(["signed", "delivered"] as const)("names a module that only a newer %s file has, as on its way", async (state) => {
    const dialog = await openWithoutExams([{ ...NEWER, state }, FILE]);
    expect(dialog.getByText(COMING)).toBeVisible();
    expect(dialog.queryByText(/^This takes away:/)).toBeNull(); // the confirmed file never had it
  });

  it("a first file that is only signed counts too", async () => {
    const dialog = await openWithoutExams([{ ...NEWER, state: "signed" }], { servers: [SERVER], results: [], confirmed: null });
    expect(dialog.getByText(COMING)).toBeVisible();
  });

  it.each<[string, Partial<FeatureFile>]>([["failed", { state: "failed" }], ["superseded", { state: "superseded" }], ["expired", { state: "signed", expires_at: "2020-01-01T00:00:00Z" }], ["older", { version: FILE.version - 60 }]])(
    "a file that is %s is not on its way", async (_name, fields) => {
      const dialog = await openWithoutExams([FILE, { ...NEWER, ...fields }]);
      expect(dialog.queryByText(/takes away/)).toBeNull();
    });

  it("reads again when it opens: what changed in another tab since the page loaded is named", async () => {
    const user = userEvent.setup();
    let runs = FILE;
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: custom(["interactive_questions"]) }, (_request, url) => (url.pathname.endsWith("/features/files/") ? Response.json({ results: [runs] }) : undefined)));
    await user.click(await screen.findByRole("switch", { name: "Reports" }));
    runs = { ...FILE, enabled: ["interactive_questions", "exams"] };
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    expect(await dialog.findByText("This takes away: Exams and quizzes")).toBeVisible();
  });

  it("reads again after a refused try, says it is checking, and takes no second try before it knows", async () => {
    const user = userEvent.setup();
    let runs = FILE;
    let posts = 0;
    let answer: () => void = () => undefined;
    let wait: Promise<void> | null = null;
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: custom(["interactive_questions"]) }, async (request, url) => {
      if (url.pathname.endsWith("/features/files/")) { await wait; return Response.json({ results: [runs] }); }
      if (request.method !== "POST" || url.pathname !== "/api/clients/c1/package/") return undefined;
      posts += 1;
      runs = { ...FILE, enabled: ["interactive_questions", "exams"] };
      wait = new Promise((resolve) => { answer = resolve; });
      return apiError(409, "stale_version", { version: 9 });
    }));
    await user.click(await screen.findByRole("switch", { name: "Reports" }));
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Apply" }));
    await user.type(dialog.getByLabelText("Reason"), "x");
    await waitFor(() => expect(dialog.getByRole("button", { name: "Confirm and record" })).toBeEnabled());
    expect(dialog.queryByText(/takes away/)).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Confirm and record" }));
    expect(await dialog.findByText("Checking what runs on the servers now…")).toBeVisible();
    expect(dialog.getByRole("button", { name: "Confirm and record" })).toBeDisabled();
    answer();
    expect(await dialog.findByText("This takes away: Exams and quizzes")).toBeVisible();
    expect(dialog.getByRole("button", { name: "Confirm and record" })).toBeEnabled();
    expect(posts).toBe(1);
  });

  it("a reading that fails now is not known, never what was read before", async () => {
    const user = userEvent.setup();
    let down = false;
    renderApp(URL_FEATURES, MANAGER, serve({ chosen: custom(["interactive_questions"]) }, (_request, url) => (down && url.pathname.endsWith("/features/files/") ? apiError(500, "boom") : undefined)));
    await user.click(await screen.findByRole("switch", { name: "Reports" }));
    down = true;
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    expect(await within(await screen.findByRole("dialog", { name: "Apply" })).findByText(/this cannot say which modules it takes away/)).toBeVisible();
  });
});
