import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import type { DomainState, PlanItem } from "./domainApi";
import { DOMAIN_CODES, domainWords, looksLikeDomain } from "./wizardSteps";

const setup = { id: "o1", client: { id: "c1", name: "Example Co", slug: "example-co" }, resume_step: "domain", version: 3, steps_total: 1, steps_done: 0, brand: {}, problems: {}, labels: {}, steps: [{ key: "domain", title: "", hint: "", live: false, state: "current", link: null }] };
const item = (over: Partial<PlanItem>): PlanItem => ({ name: "example.org", key: "@", type: "A", content: "198.51.100.7", ref: "", proxied: false, action: "create", current: [], ...over });
const state = (over: Partial<DomainState> = {}): DomainState => ({ enabled: true, domain: "example.org", zone: { added: true, status: "active", name_servers: ["ada.ns.example", "bob.ns.example"], checked_at: null, next_check_at: null }, ssl_strict: false, cache_rule: false, step: "", step_state: "", error: "", plan: [], records: [], proxy_blockers: [], ...over });
const PENDING = { ...state().zone, status: "pending" };
const MANAGER = meWith("clients.onboard", "clients.view", "clients.manage", "clients.domain.manage", "servers.view");
const OWNER = { ...MANAGER, roles: [{ id: "r0", name: "Owner", is_system: true }] };

function open(first: DomainState, me = MANAGER, answer: () => Response | undefined = () => undefined, serverStatus = "ready", more: object[] = []) {
  const at = { state: first, sent: [] as [string, unknown][], reads: [] as string[] };
  renderApp("/onboarding/o1", me, async (request, url) => {
    if (request.method === "GET") {
      if (url.pathname === "/api/onboarding/o1/") return Response.json(setup);
      if (url.pathname === "/api/onboarding/o1/checks/") return Response.json({ results: [] });
      if (url.pathname === "/api/servers/") return Response.json(page([{ id: "s1", label: "box-1", address: "198.51.100.7", status: serverStatus, ssh_host_key_fingerprint: "", archived_at: null, client: "c1" }, ...more]));
      if (url.pathname === "/api/clients/c1/") return Response.json({ id: "c1", version: 5, domain: at.state.domain, contacts: [] });
      if (url.pathname === "/api/clients/c1/cloudflare/") { at.reads.push(url.search); return Response.json(at.state); }
      return undefined;
    }
    at.sent.push([url.pathname.replace("/api/clients/c1/", ""), await request.json()]);
    return answer() ?? Response.json(at.state);
  });
  return at;
}

const CONFIRM_FIRST = "Confirm the server first: the records need its address and its fingerprint.";
const CONFIRMED = { id: "s2", label: "box-2", address: "198.51.100.8", status: "planned", ssh_host_key_fingerprint: "SHA256:example", archived_at: null, client: "c1" };

describe("the wizard's domain step", () => {
  it("writes the records before Prepare, on a planned server whose fingerprint is confirmed", async () => {
    const user = userEvent.setup();
    const at = open(state({ proxy_blockers: [{ code: "real_ip_unconfirmed" }] }), OWNER, undefined, "planned", [CONFIRMED]);
    await user.click(await screen.findByRole("button", { name: "Write the records" }));
    await waitFor(() => expect(at.sent).toEqual([["cloudflare/records/", { server: "s2", confirm: [] }]]));
    expect(screen.queryByText("For a technical person: the visitor's address")).toBeNull(); // nothing is installed on it yet
  });

  it("never offers a planned server while another one is in use", async () => {
    const user = userEvent.setup();
    const at = open(state(), MANAGER, undefined, "ready", [CONFIRMED]);
    await user.click(await screen.findByRole("button", { name: "Write the records" }));
    await waitFor(() => expect(at.sent).toEqual([["cloudflare/records/", { server: "s1", confirm: [] }]]));
    expect(screen.queryByText("Server the names point at")).toBeNull();
  });

  it("takes the bare name only, and saves it on the client", async () => {
    const user = userEvent.setup();
    const at = open(state({ domain: "" }), MANAGER, () => { at.state = state({ zone: { ...PENDING, added: false } }); return undefined; });
    const field = await screen.findByRole("textbox", { name: "Client domain" });
    const save = screen.getByRole("button", { name: "Save the domain" });
    for (const wrong of ["https://example.org", "www.example.org", "example"]) {
      await user.clear(field);
      await user.type(field, wrong);
      expect(save).toBeDisabled();
      expect(screen.getByText("Type only the domain name, like name.com")).toBeVisible();
    }
    await user.clear(field);
    await user.type(field, "Example.org");
    await user.click(save);
    await waitFor(() => expect(at.sent).toEqual([["", { version: 5, domain: "example.org" }]]));
    expect(await screen.findByRole("button", { name: "Add to Cloudflare" })).toBeVisible();
  });

  it("before the nameservers change it warns about the domain's email, and shows both in full", async () => {
    const user = userEvent.setup();
    const at = open(state({ zone: PENDING }));
    const part = within(await screen.findByRole("region", { name: "Change the nameservers" }));
    expect(part.getByText(/email above all/)).toBeVisible();
    expect(part.getByText("ada.ns.example")).toBeVisible();
    expect(part.getByText("bob.ns.example")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Through Cloudflare" })).toBeNull();
    await user.click(part.getByRole("button", { name: "Check now" }));
    await waitFor(() => expect(at.sent).toEqual([["cloudflare/check/", {}]]));
  });

  it("replaces another record only when it is ticked", async () => {
    const user = userEvent.setup();
    const plan = [item({ action: "confirm", ref: "a".repeat(24), current: [{ type: "A", content: "203.0.113.9", proxied: false }] }), item({ name: "api.example.org", key: "api", action: "confirm", ref: "b".repeat(24), current: [{ type: "A", content: "203.0.113.8", proxied: false }] }), item({ name: "www.example.org", key: "www", action: "manual" })];
    const at = open(state({ step: "records", step_state: "done", error: "needs_confirmation", plan }));
    await user.click(await screen.findByRole("checkbox", { name: /^example\.org.*203\.0\.113\.9/ }));
    expect(screen.getByText("Some names have more than one record")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Write the records" }));
    await waitFor(() => expect(at.sent).toEqual([["cloudflare/records/", { server: "s1", confirm: ["a".repeat(24)] }]]));
  });

  it("asks for the named server's blockers, says them, and keeps the button closed", async () => {
    const at = open(state({ proxy_blockers: [{ code: "min_release_unset" }, { code: "real_ip_unconfirmed" }] }));
    const part = within(await screen.findByRole("region", { name: "Through Cloudflare" }));
    expect(part.getAllByRole("listitem").map((row) => row.textContent)).toEqual([domainWords("min_release_unset"), domainWords("real_ip_unconfirmed")]);
    expect(part.getByRole("button", { name: "Send visitors through Cloudflare" })).toBeDisabled();
    expect(at.reads.every((query) => query === "?server=s1")).toBe(true);
    expect(screen.queryByText("For a technical person: the visitor's address")).toBeNull(); // Owners only
  });

  it("an Owner confirms the server's nginx with its name typed", async () => {
    const user = userEvent.setup();
    const at = open(state({ proxy_blockers: [{ code: "real_ip_unconfirmed" }] }), OWNER);
    await user.click(await screen.findByText("For a technical person: the visitor's address"));
    const form = within(screen.getByRole("form", { name: "Confirm the server's nginx" }));
    await user.type(form.getByRole("textbox"), "box-1");
    await user.click(form.getByRole("button", { name: "It is installed" }));
    await waitFor(() => expect(at.sent).toEqual([["cloudflare/real-ip/", { server: "s1", label: "box-1" }]]));
  });

  it("changes the whole domain's SSL mode only when that is ticked", async () => {
    const user = userEvent.setup();
    const at = open(state({ step: "proxy", step_state: "failed", error: "needs_zone_confirmation" }));
    await user.click(await screen.findByRole("checkbox", { name: /SSL mode of the whole domain/ }));
    await user.click(screen.getByRole("button", { name: "Send visitors through Cloudflare" }));
    await waitFor(() => expect(at.sent).toEqual([["cloudflare/proxy/", { server: "s1", confirm: [], confirm_zone_settings: true }]]));
  });

  it("while a step runs every button waits, and a refusal is said in words", async () => {
    const user = userEvent.setup();
    open(state({ zone: { ...PENDING, added: false } }), MANAGER, () => apiError(409, "busy"));
    await user.click(await screen.findByRole("button", { name: "Add to Cloudflare" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("A step is still running. Wait for it to finish.");
  });

  it("a running step closes the buttons", async () => {
    open(state({ step: "records", step_state: "running" }));
    expect(await screen.findByText("Writing the records…")).toBeVisible();
    expect(screen.getByRole("button", { name: "Write the records" })).toBeDisabled();
  });

  it("without Cloudflare it says so and lists the four names to make by hand", async () => {
    open(state({ enabled: false, zone: { ...PENDING, added: false } }));
    expect(await screen.findByText("Cloudflare is not connected yet")).toBeVisible();
    for (const name of ["example.org", "www.example.org", "dashboard.example.org", "api.example.org"]) expect(screen.getAllByText(name).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Add to Cloudflare" })).toBeNull();
  });

  it("does not call a server missing that the person just may not see", async () => {
    open(state(), meWith("clients.onboard", "clients.view"));
    expect(await screen.findByText("Writing the records needs the permission to see servers.")).toBeVisible();
    expect(screen.queryByText(CONFIRM_FIRST)).toBeNull();
  });

  it("offers records only for a confirmed server, and no change to someone who only reads", async () => {
    open(state(), meWith("clients.onboard", "clients.view", "servers.view"), undefined, "planned");
    expect(await screen.findByText(CONFIRM_FIRST)).toBeVisible();
    expect(screen.getByText("Changing the domain needs the permission to manage clients' domains.")).toBeVisible();
    for (const name of ["Write the records", "Check now", "Send visitors through Cloudflare"]) expect(screen.queryByRole("button", { name })).toBeNull();
  });
});

it("checks a domain as the server does", () => {
  expect(["example.org", "a-b.co.uk", "xn--a.example"].filter(looksLikeDomain)).toHaveLength(3);
  expect(["", "example", "Example.org", "-a.org", "a-.org", "a..org", "a.org/x", "10.0.0.1", "a.org."].filter(looksLikeDomain)).toEqual([]);
});

it("every code the backend can answer has its sentence, and its Arabic", () => {
  const read = (file: string) => readFrontendFile(`../backend/cloudflare/${file}`);
  const codes = new Set([...(read("services.py") + read("api.py")).matchAll(/(?:Stop|ApiError|Conflict|Invalid)\((?:[^()]|\([^()]*\))*?"([a-z_]+)"(?:, numbers)?\)/g)].map((found) => found[1]!));
  for (const found of read("gate.py").matchAll(/^ {4}"([a-z_]+)":/gm)) codes.add(found[1]!);
  for (const found of read("services.py").matchAll(/error = "([a-z_]+)"|S\.FAILED, "([a-z_]+)"/g)) codes.add((found[1] ?? found[2])!);
  expect(codes.size).toBeGreaterThan(20); // the scan bites
  expect([...codes].filter((code) => code !== "not_found" && domainWords(code) === "The last Cloudflare step failed.")).toEqual([]);
  expect([...DOMAIN_CODES().map(domainWords), domainWords("no_such_code")].filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
});
