import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { ClientDetail } from "@/features/fleet/fleetApi";
import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { BrandEditDetail, BrandEditSummary } from "./brandEditApi";
import { FIELD_NAMES } from "./brandFields";
import type { BrandField, OnboardingDetail } from "./onboardingApi";

const BRAND_PAGE = "/clients/c1/brand";
const BRAND_EDITOR = meWith("clients.brand.edit");
const EDITS_API = "/api/brand-edits/";
const EDIT_API = `${EDITS_API}e1/`;
const CLIENT = { id: "c1", name: "Example Co", slug: "example-co" };
const OLD_PHONE = "+1 202 555 0101";
const NEW_PHONE = "+1 202 555 0102";
const SWITCH_REASON = "Brand edits are paused while the platform is being updated.";
const PR = { number: 41, url: "https://github.com/example-owner/example-platform/pull/41" };
const FIRST_PROBLEM = "1 field needs a look. Show the first.";
const EMPTY_ASSET = { present: false, suffix: "" };

function edit(over: Partial<BrandEditDetail> = {}): BrandEditDetail {
  const brand = Object.fromEntries(FIELD_NAMES.map((field) => [field, ""])) as Record<BrandField, string>;
  Object.assign(brand, { name_primary: CLIENT.name, color_primary: "#1f3a8a", font_display: "Cairo", lang: "en", phone: OLD_PHONE });

  return {
    id: "e1",
    client: CLIENT,
    state: "draft",
    state_label: "Draft",
    version: 5,
    pr: null,
    reason_code: "",
    reason: "",
    merge_sha: "",
    created_at: "2026-12-16T09:00:00Z",
    updated_at: "2026-12-16T10:00:00Z",
    finished_at: null,
    switch: { enabled: true, reason: "" },
    brand,
    before: { ...brand },
    problems: {},
    labels: { phone: "Phone", logo: "Logo" },
    assets: {
      logo: { before: { present: true, suffix: ".png" }, after: EMPTY_ASSET },
      iconmark: { before: EMPTY_ASSET, after: EMPTY_ASSET },
      favicon: { before: { present: true, suffix: ".ico" }, after: EMPTY_ASSET },
    },
    preview: { light_surface: "white", dark_surface: "black", header_text: "white" },
    previewed: false,
    diff: [],
    replaced: [],
    files: [],
    refusal: null,
    base_sha: "",
    branch: "",
    status_seen: "",
    confirmed_by: "",
    confirmed_at: null,
    wait_until: null,
    ...over,
  };
}

function list(results: BrandEditSummary[], switchOn = true): Response {
  return Response.json({ switch: { enabled: switchOn, reason: switchOn ? "" : SWITCH_REASON }, results });
}

function isEditList(request: Request, url: URL): boolean {
  return request.method === "GET" && url.pathname === EDITS_API && url.search === "?client=c1";
}

function readEdit(request: Request, url: URL, latest: BrandEditDetail): Response | undefined {
  if (isEditList(request, url)) return list([latest]);
  if (request.method === "GET" && url.pathname === EDIT_API) return Response.json(latest);
  return undefined;
}

const WAITING_HEADING = "Waiting for the platform's checks";

describe("editing a client's brand", () => {
  it("refuses access without the brand edit permission and makes no brand edit request", async () => {
    const { fetch } = renderApp(BRAND_PAGE, meWith("clients.view"));

    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((request) => request.includes(EDITS_API))).toEqual([]);
  });

  it("disables editing and shows the reason when brand edits are switched off", async () => {
    renderApp(BRAND_PAGE, BRAND_EDITOR, (request, url) =>
      isEditList(request, url) ? list([], false) : undefined,
    );

    expect(await screen.findByRole("button", { name: "Edit brand" })).toBeDisabled();
    expect(screen.getByText(SWITCH_REASON)).toBeVisible();
  });

  it("starts an edit for the client when none exists", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let latest: BrandEditDetail | undefined;
    renderApp(BRAND_PAGE, BRAND_EDITOR, async (request, url) => {
      if (request.method === "POST" && url.pathname === EDITS_API) {
        bodies.push(await request.json());
        latest = edit({ state: "reading", state_label: "Reading" });
        return Response.json(latest, { status: 201 });
      }
      if (latest) return readEdit(request, url, latest);
      return isEditList(request, url) ? list([]) : undefined;
    });

    await user.click(await screen.findByRole("button", { name: "Edit brand" }));

    expect(await screen.findByText(/Reading Example Co's current brand/)).toBeVisible();
    expect(bodies).toEqual([{ client: "c1" }]);
  });

  it("prefills the draft and saves the changed phone before requesting a preview", async () => {
    const user = userEvent.setup();
    let latest = edit();
    const savedBodies: unknown[] = [];
    const previewBodies: unknown[] = [];
    const { fetch } = renderApp(BRAND_PAGE, BRAND_EDITOR, async (request, url) => {
      if (request.method === "PUT" && url.pathname === `${EDIT_API}brand/`) {
        savedBodies.push(await request.json());
        latest = { ...latest, brand: { ...latest.brand, phone: NEW_PHONE }, version: 6 };
        return Response.json(latest);
      }
      if (request.method === "POST" && url.pathname === `${EDIT_API}preview/`) {
        previewBodies.push(await request.json());
        latest = { ...latest, previewed: true, version: 7 };
        return Response.json(latest);
      }
      return readEdit(request, url, latest);
    });

    const phone = await screen.findByRole("textbox", { name: "Phone" });
    expect(phone).toHaveValue(OLD_PHONE);
    const review = screen.getByRole("button", { name: "Review the change" });
    expect(review).toBeDisabled();

    await user.clear(phone);
    await user.type(phone, NEW_PHONE);
    expect(review).toBeEnabled();
    await user.click(review);

    expect(await screen.findByRole("button", { name: "Confirm and send" })).toBeEnabled();
    expect(savedBodies).toEqual([{ version: 5, values: expect.objectContaining({ phone: NEW_PHONE }) }]);
    expect(previewBodies).toEqual([{ version: 6 }]);
    expect(requestsOf(fetch).filter((request) => /^(PUT|POST) \/api\/brand-edits\//.test(request))).toEqual([
      `PUT ${EDIT_API}brand/`,
      `POST ${EDIT_API}preview/`,
    ]);
  });

  it("a client's brand that someone else saved meanwhile is not put back to the old values", async () => {
    let latest = edit();
    const phones: unknown[] = [];
    const user = userEvent.setup();
    renderApp(BRAND_PAGE, BRAND_EDITOR, async (request, url) => {
      if (request.method === "PUT" && url.pathname.endsWith("/brand/")) {
        const body = (await request.json()) as { version: number; values: Record<string, string> };
        phones.push(body);
        if (phones.length === 1) {
          latest = { ...latest, version: latest.version + 1, brand: { ...latest.brand, email: "other@example.test" } };
          return apiError(409, "stale_version");
        }
        latest = { ...latest, version: latest.version + 1, brand: { ...latest.brand, ...body.values } };
        return Response.json(latest);
      }
      return readEdit(request, url, latest);
    });
    const name = await screen.findByLabelText("Brand name");
    await user.type(name, " Two");
    await user.click(screen.getByRole("button", { name: "Save and come back later" }));
    expect(await screen.findByDisplayValue("other@example.test")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save and come back later" }));
    expect(await screen.findByText("Saved. You can leave and come back later.")).toBeVisible();
    expect(phones[1]).toEqual({ version: latest.version - 1, values: { name_primary: latest.brand.name_primary } });
    expect(latest.brand.email).toBe("other@example.test");
  });

  it("shows both header previews and the changes before sending the reviewed version", async () => {
    const user = userEvent.setup();
    const draft = edit();
    let latest = edit({
      previewed: true,
      brand: { ...draft.brand, phone: NEW_PHONE },
      assets: { ...draft.assets, logo: { ...draft.assets.logo, after: { present: true, suffix: ".png" } } },
      diff: [{ field: "phone", label: "Phone", before: OLD_PHONE, after: NEW_PHONE }],
      replaced: ["logo"],
      files: [
        { path: "clients/example-co/brand.json", change: "changed" },
        { path: "clients/example-co/logo.png", change: "changed" },
      ],
    });
    const bodies: unknown[] = [];
    renderApp(BRAND_PAGE, BRAND_EDITOR, async (request, url) => {
      if (request.method === "POST" && url.pathname === `${EDIT_API}confirm/`) {
        bodies.push(await request.json());
        latest = { ...latest, state: "waiting", state_label: "Waiting", pr: PR };
        return Response.json(latest);
      }
      return readEdit(request, url, latest);
    });

    expect(await screen.findByRole("region", { name: "Headers: Now" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Headers: After this change" })).toBeVisible();
    const phoneRow = within(screen.getByRole("row", { name: /^Phone / }));
    expect(phoneRow.getAllByRole("cell").map((cell) => cell.textContent)).toEqual([OLD_PHONE, NEW_PHONE]);
    const logoRow = within(screen.getByRole("row", { name: /^Logo / }));
    expect(logoRow.getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["The current picture", "A new picture"]);
    await user.click(screen.getByText("Files on the platform (2)"));
    expect(screen.getByText("clients/example-co/logo.png")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Confirm and send" }));

    expect(await screen.findByRole("heading", { name: WAITING_HEADING })).toBeVisible();
    expect(bodies).toEqual([{ version: 5 }]);
  });

  it("asks for an authenticator code and retries sending the same version after confirmation", async () => {
    const user = userEvent.setup();
    const purpose = "clients.brand_edit";
    const code = "246810";
    const confirmBodies: unknown[] = [];
    const stepUpBodies: unknown[] = [];
    let proven = false;
    let latest = edit({ previewed: true });
    renderApp(BRAND_PAGE, BRAND_EDITOR, async (request, url) => {
      if (request.method === "POST" && url.pathname === `${EDIT_API}confirm/`) {
        confirmBodies.push(await request.json());
        if (!proven) return apiError(403, "step_up_required", { purpose });
        proven = false;
        latest = { ...latest, state: "waiting", state_label: "Waiting", pr: PR };
        return Response.json(latest);
      }
      if (request.method === "POST" && url.pathname === "/api/auth/step-up/") {
        stepUpBodies.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      return readEdit(request, url, latest);
    });

    await user.click(await screen.findByRole("button", { name: "Confirm and send" }));
    const dialog = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(dialog).toHaveAccessibleDescription(/Send this brand change to the platform/);
    expect(confirmBodies).toEqual([{ version: 5 }]);
    await user.type(within(dialog).getByLabelText("Authenticator code"), code);
    await user.click(within(dialog).getByRole("button", { name: "Confirm" }));

    expect(await screen.findByRole("heading", { name: WAITING_HEADING })).toBeVisible();
    expect(stepUpBodies).toEqual([{ purpose, code }]);
    expect(confirmBodies).toEqual([{ version: 5 }, { version: 5 }]);
  });

  it("shows the pending platform checks and links to the opened pull request", async () => {
    const latest = edit({ state: "waiting", state_label: "Waiting", pr: PR, confirmed_by: "Sample Person" });
    renderApp(BRAND_PAGE, BRAND_EDITOR, (request, url) => readEdit(request, url, latest));

    expect(await screen.findByRole("heading", { name: WAITING_HEADING })).toBeVisible();
    expect(screen.getByText("Confirmed by Sample Person")).toBeVisible();
    expect(screen.getByRole("link", { name: "Pull request #41" })).toHaveAttribute("href", PR.url);
  });

  it("shows the latest merged outcome and offers to start a new edit", async () => {
    const latest = edit({ state: "merged", state_label: "Merged", pr: PR });
    renderApp(BRAND_PAGE, BRAND_EDITOR, (request, url) =>
      isEditList(request, url) ? list([latest]) : undefined,
    );

    expect(await screen.findByText("Merged into the platform.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Start a new edit" })).toBeEnabled();
  });

  it("shows why the latest edit needs a person and links to the pull request", async () => {
    const reason = "The platform checks need a manual review.";
    const latest = edit({ state: "needs_person", state_label: "Waiting for a person", reason, pr: PR });
    renderApp(BRAND_PAGE, BRAND_EDITOR, (request, url) =>
      isEditList(request, url) ? list([latest]) : undefined,
    );

    expect(await screen.findByText("Waiting for a person")).toBeVisible();
    expect(screen.getByText(reason)).toBeVisible();
    expect(screen.getByRole("link", { name: "Pull request #41" })).toHaveAttribute("href", PR.url);
  });

  it("the first refused review already moves focus to the field the save found wrong", async () => {
    const user = userEvent.setup();
    let latest = edit();
    renderApp(BRAND_PAGE, BRAND_EDITOR, async (request, url) => {
      if (request.method === "PUT" && url.pathname === `${EDIT_API}brand/`) {
        latest = { ...latest, brand: { ...latest.brand, phone: "abc" }, version: 6, problems: { phone: ["Use digits and spaces only."] } };
        return Response.json(latest);
      }
      if (request.method === "POST" && url.pathname === `${EDIT_API}preview/`) return apiError(400, "brand_has_problems");
      return readEdit(request, url, latest);
    });

    const phone = await screen.findByRole("textbox", { name: "Phone" });
    await user.clear(phone);
    await user.type(phone, "abc");
    await user.click(screen.getByRole("button", { name: "Review the change" }));

    expect(await screen.findByText("Some fields need a look first. They are marked below.")).toBeVisible();
    expect(document.activeElement).toBe(phone);
  });

  it("moves focus to the phone field from the draft's problem count", async () => {
    const user = userEvent.setup();
    const latest = edit({ problems: { phone: ["Use digits and spaces only."] } });
    renderApp(BRAND_PAGE, BRAND_EDITOR, (request, url) => readEdit(request, url, latest));

    const showFirst = await screen.findByRole("button", { name: FIRST_PROBLEM });
    const phone = screen.getByRole("textbox", { name: "Phone" });
    await user.click(showFirst);

    expect(document.activeElement).toBe(phone);
  });
});

describe("a client's brand edit in Arabic", () => {
  const ARABIC = { ...BRAND_EDITOR, language: "ar" as const };

  it("names the page, the changes and the buttons in Arabic", async () => {
    const latest = edit({
      previewed: true, replaced: ["logo"], diff: [{ field: "phone", label: "Phone", before: OLD_PHONE, after: "" }],
      files: [{ path: "clients/example-co/brand.json", change: "changed" }],
    });
    renderApp(BRAND_PAGE, ARABIC, (request, url) => readEdit(request, url, latest));

    expect(await screen.findByRole("button", { name: "أكّد وابعت" })).toBeEnabled();
    expect(screen.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["الخانة", "دلوقتي", "بعد التعديل"]);
    const [, phone, logo] = screen.getAllByRole("row");
    expect(within(phone!).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([OLD_PHONE, "(فاضية)"]);
    expect(within(logo!).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["الصورة الحالية", "صورة جديدة"]);
  });

  it.each([
    ["needs_person", "One of the platform's checks failed. A person must look at the pull request.", "واحد من فحوصات المنصة فشل. لازم حد يراجع طلب الدمج."],
    ["refused", "The platform's folder for this client has no file public/student/logo.png. Ask the owner.", "ملفات العميل ده على المنصة ناقصها الملف \u2068public/student/logo.png\u2069. اسأل المالك."],
  ] as const)("says why a %s edit stopped", async (state, reason, words) => {
    renderApp(BRAND_PAGE, ARABIC, (request, url) => (isEditList(request, url) ? list([edit({ state, reason })]) : undefined));

    expect(await screen.findByText(words)).toBeVisible();
    expect(screen.getByRole("button", { name: "ابدأ تعديل جديد" })).toBeEnabled();
  });
});

it("moves focus to the email field from the onboarding Brand step's problem count", async () => {
  const user = userEvent.setup();
  const draft = edit();
  const stepKeys = ["client", "contract", "server", "domain", "brand", "prepare", "package", "deploy", "support", "live"];
  const emptyAsset = { ...EMPTY_ASSET, size: 0 };
  const detail: OnboardingDetail = {
    id: "o1",
    client: CLIENT,
    brand_done: false,
    steps_done: 0,
    steps_total: stepKeys.length,
    resume_step: "brand",
    created_at: draft.created_at,
    updated_at: draft.updated_at,
    version: 3,
    steps: stepKeys.map((key) => ({
      key,
      title: key === "brand" ? "Brand" : `Step ${key}`,
      hint: "A hint",
      live: key === "brand",
      state: "next",
      link: null,
    })),
    brand: draft.brand,
    problems: { email: ["Fill this in."] },
    labels: {},
    assets: { logo: emptyAsset, iconmark: emptyAsset, favicon: emptyAsset },
    preview: draft.preview,
    brand_request: { enabled: false, reason: "Sending to the platform is unavailable." },
  };
  renderApp("/onboarding/o1", meWith("clients.onboard"), (request, url) =>
    request.method === "GET" && url.pathname === "/api/onboarding/o1/" ? Response.json(detail) : undefined,
  );

  const showFirst = await screen.findByRole("button", { name: FIRST_PROBLEM });
  const email = screen.getByRole("textbox", { name: "Email" });
  await user.click(showFirst);

  expect(document.activeElement).toBe(email);
});

describe("the Brand link on the client sheet", () => {
  const client: ClientDetail = {
    ...CLIENT,
    kind: "customer", stage: "uat", status: "active", support_policy: "stop",
    support_until: null, contract_start: "2026-01-01", contract_end: null, notes: "", domain: "", version: 1,
    pinned_release: null, pinned_release_tag: null, pin_attention: null,
    update_eligibility: { allowed: true, reason: "support_active" },
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
    contacts: [{ id: "p1", name: "Sample Contact", email: "sample@example.test", phone: OLD_PHONE, role_label: "Head teacher" }],
  };

  function serveClient(request: Request, url: URL): Response | undefined {
    if (isEditList(request, url)) return list([]);
    if (request.method !== "GET") return undefined;
    if (url.pathname === "/api/clients/") {
      const summary = Object.fromEntries(Object.entries(client).filter(([key]) => key !== "contacts"));
      return Response.json(page([summary]));
    }
    if (url.pathname === "/api/clients/c1/") return Response.json(client);
    return undefined;
  }

  it("links to the client's brand page for a brand editor", async () => {
    renderApp("/clients?client=c1", meWith("clients.view", "clients.brand.edit"), serveClient);

    const sheet = within(await screen.findByRole("dialog", { name: CLIENT.name }));
    expect(sheet.getByRole("link", { name: "Brand" })).toHaveAttribute("href", BRAND_PAGE);
  });

  it("omits the Brand link for a client viewer without brand edit permission", async () => {
    renderApp("/clients?client=c1", meWith("clients.view"), serveClient);

    const sheet = within(await screen.findByRole("dialog", { name: CLIENT.name }));
    expect(sheet.queryByRole("link", { name: "Brand" })).not.toBeInTheDocument();
  });
});
