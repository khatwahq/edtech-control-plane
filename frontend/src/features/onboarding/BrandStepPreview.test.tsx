import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { FIELD_NAMES } from "./brandFields";
import type { BrandField, OnboardingDetail } from "./onboardingApi";

const STEP_KEYS = ["client", "contract", "server", "domain", "brand", "prepare", "package", "deploy", "support", "live"];

function detail(over: Partial<OnboardingDetail> = {}): OnboardingDetail {
  const brand = Object.fromEntries(FIELD_NAMES.map((name) => [name, ""])) as Record<BrandField, string>;
  Object.assign(brand, { name_primary: "Example Co", color_primary: "#1f3a8a", color_accent: "#f2b01e", font_body: "Cairo", font_display: "Cairo", lang: "ar" });
  return {
    id: "o1", client: { id: "c1", name: "Example Co", slug: "example-co" }, brand_done: false, steps_done: 0, steps_total: 10,
    updated_at: "2026-12-16T10:00:00Z", created_at: "2026-12-16T09:00:00Z", version: 3,
    steps: STEP_KEYS.map((key, index) => ({ key, title: key === "brand" ? "Brand" : `Step ${key}`, hint: "A hint", live: key === "brand", state: index < 4 ? "current" : "next", link: null })),
    brand, problems: {}, labels: {},
    assets: { logo: { present: false, size: 0, suffix: "" }, iconmark: { present: false, size: 0, suffix: "" }, favicon: { present: false, size: 0, suffix: "" } },
    preview: { light_surface: "white", dark_surface: "black", header_text: "white" },
    brand_request: { enabled: false, reason: "off" },
    ...over,
  } as OnboardingDetail;
}

const open = (d: OnboardingDetail, preview: object) => renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => {
  if (url.pathname === "/api/onboarding/preview/") return Response.json(preview);
  return url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined;
});

describe("the Brand step's platform preview (W-1b)", () => {
  it("shows the newest ready preview in a sandboxed frame (allow-scripts only)", async () => {
    open(detail(), { state: "ok", version: "v1.3.0", url: "/preview/v1.3.0/" });
    const frame = await screen.findByTitle("Preview of the client's pages");
    expect(frame).toHaveAttribute("src", "/preview/v1.3.0/");
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(screen.queryByText("How the headers will look")).not.toBeInTheDocument();
  });

  it("says 'No preview for this release' in plain words and keeps the form and the header sketch", async () => {
    open(detail(), { state: "none", reason: "none" });
    expect(await screen.findByText("No preview for this release")).toBeInTheDocument();
    expect(screen.getByText("How the headers will look")).toBeInTheDocument();
    expect(screen.getByLabelText("Brand name")).toBeInTheDocument();
    expect(screen.queryByTitle("Preview of the client's pages")).not.toBeInTheDocument();
  });

  it("a refused or failed preview gets its own sentence and a way to check again", async () => {
    open(detail(), { state: "none", reason: "sha_mismatch" });
    expect(await screen.findByText(/refused because it is damaged or unsafe/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/sha_mismatch|sha256/);
  });

  it("'N fields need a look' takes the person to the first field that needs attention", async () => {
    const d = detail({ problems: { phone: ["Fill this in."], email: ["Fill this in."] } });
    const user = userEvent.setup();
    open(d, { state: "none", reason: "none" });
    await user.click(await screen.findByRole("button", { name: "2 fields need a look." }));
    await waitFor(() => expect(screen.getByLabelText("Phone")).toHaveFocus());
  });

  it("a problem on the logo, which is not an input, still gets the focus", async () => {
    const d = detail({ problems: { logo: ["Upload a file."] } });
    const user = userEvent.setup();
    open(d, { state: "none", reason: "none" });
    await user.click(await screen.findByRole("button", { name: "1 field needs a look." }));
    await waitFor(() => expect(screen.getByText("Upload a file.")).toHaveFocus());
  });
});
