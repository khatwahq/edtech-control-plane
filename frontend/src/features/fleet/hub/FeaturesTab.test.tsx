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
