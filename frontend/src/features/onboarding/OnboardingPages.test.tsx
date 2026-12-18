import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { FIELD_NAMES } from "./brandFields";
import type { BrandField, OnboardingDetail } from "./onboardingApi";

const STEP_KEYS = ["client", "contract", "server", "domain", "brand", "prepare", "package", "deploy", "support", "live"];

function detail(over: Partial<OnboardingDetail> = {}): OnboardingDetail {
  const brand = Object.fromEntries(FIELD_NAMES.map((name) => [name, ""])) as Record<BrandField, string>;
  Object.assign(brand, { name_primary: "Example Co", color_primary: "#1f3a8a", color_accent: "#f2b01e", font_body: "Cairo", font_display: "Cairo", lang: "ar" });
  return {
    id: "o1", client: { id: "c1", name: "Example Co", slug: "example-co" }, brand_done: false, steps_done: 1, steps_total: 10,
    updated_at: "2026-12-16T10:00:00Z", created_at: "2026-12-16T09:00:00Z", version: 3,
    steps: STEP_KEYS.map((key) => ({
      key, title: key === "brand" ? "Brand" : `Step ${key}`, hint: "A hint", live: key === "brand",
      state: key === "client" || (key === "brand" && over.brand_done) ? "done" : key === "brand" ? "current" : "next",
      link: key === "contract" ? "/finance/contracts" : null,
    })),
    brand, problems: {}, labels: {},
    assets: { logo: { present: false, size: 0, suffix: "" }, iconmark: { present: false, size: 0, suffix: "" }, favicon: { present: false, size: 0, suffix: "" } },
    preview: { light_surface: "white", dark_surface: "black", header_text: "white" },
    brand_request: { enabled: false, reason: "Needs the owner's GitHub token to open the platform request." },
    ...over,
  } as OnboardingDetail;
}

const summary = (d: OnboardingDetail) => ({ id: d.id, client: d.client, brand_done: d.brand_done, steps_done: d.steps_done, steps_total: d.steps_total, updated_at: d.updated_at, created_at: d.created_at });

describe("the onboarding wizard (W-1)", () => {
  it("lists the onboardings in progress and lets a person resume one", async () => {
    const d = detail();
    renderApp("/onboarding", meWith("clients.onboard"), (_request, url) => {
      if (url.pathname === "/api/onboarding/") return Response.json({ results: [summary(d)] });
      if (url.pathname === "/api/onboarding/clients/") return Response.json({ results: [{ id: "c2", name: "Second Co", slug: "second-co" }] });
      return undefined;
    });
    expect(await screen.findByText("Example Co")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Continue Example Co" })).toHaveAttribute("href", "/onboarding/o1");
    expect(screen.getByRole("form", { name: "Start an onboarding" })).toBeInTheDocument();
  });

  it("without clients.onboard the page is refused and nothing is asked", async () => {
    const { fetch } = renderApp("/onboarding", meWith("clients.view"));
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/onboarding"))).toEqual([]);
  });

  it("shows the step states and opens Brand by default", async () => {
    const d = detail();
    renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined));
    const steps = within(await screen.findByRole("navigation", { name: "Onboarding steps" }));
    expect(steps.getAllByRole("listitem")).toHaveLength(10);
    expect(within(steps.getByRole("button", { name: /Step client/ })).getByText("Done")).toBeInTheDocument();
    expect(within(steps.getByRole("button", { name: /Brand/ })).getByText("Current")).toBeInTheDocument();
    expect(within(steps.getByRole("button", { name: /Step contract/ })).getByText("Next")).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Brand" })).toBeInTheDocument();
  });

  it("links to the existing screen for a step outside the wizard and shows a hint when there is no link", async () => {
    const d = detail();
    const user = userEvent.setup();
    renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined));
    await user.click(await screen.findByRole("button", { name: /Step contract/ }));
    expect(screen.getByRole("link", { name: "Open Contracts" })).toHaveAttribute("href", "/finance/contracts");
    expect(screen.queryByText("Coming next")).not.toBeInTheDocument();
    expect(screen.queryByText(/not part of the wizard yet/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Step domain/ }));
    expect(screen.getByText("A hint")).toHaveClass("text-muted-foreground");
    expect(screen.queryByRole("link", { name: /^Open/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Coming next")).not.toBeInTheDocument();
  });

  it("shows a problem next to its own field and no JSON or path anywhere", async () => {
    const d = detail({ problems: { color_primary: ["The brand name on the student header is too faint to read: 3.2 to 1, it needs 7 to 1. Pick a different colour."], logo: ["Upload a file."] } });
    renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined));
    expect(await screen.findByText(/too faint to read: 3.2 to 1/)).toBeInTheDocument();
    expect(screen.getByText("Upload a file.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/brand\.json|\$\.|schema|\.json/);
  });

  it("saves the typed values with the version, and shows a stale version as a plain sentence", async () => {
    const d = detail();
    const user = userEvent.setup();
    let stale = true;
    const { fetch } = renderApp("/onboarding/o1", meWith("clients.onboard"), async (request, url) => {
      if (url.pathname === "/api/onboarding/o1/brand/" && request.method === "PUT") {
        const body = (await request.json()) as { version: number; values: Record<string, string> };
        expect(body.version).toBe(3);
        expect(body.values.name_primary).toBe("Example Co Two");
        if (stale) { stale = false; return apiError(409, "stale_version", { version: 4, current: d }); }
        return Response.json({ ...d, version: 4 });
      }
      return url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined;
    });
    const name = await screen.findByLabelText("Brand name");
    await user.clear(name);
    await user.type(name, "Example Co Two");
    await user.click(screen.getByRole("button", { name: "Save and come back later" }));
    expect(await screen.findByText(/Someone else changed this/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save and come back later" }));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "PUT /api/onboarding/o1/brand/")).toHaveLength(2));
  });

  it("the finished step offers the download and shows the brand request switched off with its reason", async () => {
    const d = detail({ brand_done: true, steps_done: 2 });
    renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined));
    expect(await screen.findByRole("link", { name: "Download the brand files" })).toHaveAttribute("href", "/api/onboarding/o1/brand.zip");
    const request = screen.getByRole("button", { name: "Create brand request" });
    expect(request).toBeDisabled();
    expect(screen.getByText(/Needs the owner's GitHub token/)).toBeInTheDocument();
  });

  it("an upload the server refuses shows its sentence under that file", async () => {
    const d = detail();
    const user = userEvent.setup();
    renderApp("/onboarding/o1", meWith("clients.onboard"), async (request, url) => {
      if (url.pathname === "/api/onboarding/o1/assets/logo/" && request.method === "POST") {
        expect(url.search).toBe("?version=3"); // the draft's version travels with the upload
        return apiError(400, "asset_refused", { message: "This SVG contains something that is not allowed (scripts, links to other sites or embedded data)." });
      }
      return url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined;
    });
    const input = await screen.findByLabelText("Logo file");
    await user.upload(input, new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }));
    expect(await screen.findByText(/This SVG contains something that is not allowed/)).toBeInTheDocument();
  });
});
