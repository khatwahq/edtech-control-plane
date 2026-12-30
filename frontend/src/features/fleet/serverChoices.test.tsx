import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const entry = (id: string, name: string, extra = {}) => ({ id, name, order: 1, is_active: true, is_default: false, version: 1, servers: 0, ...extra });
const CATALOGS = {
  providers: [entry("p1", "Contabo", { is_default: true }), entry("p2", "Hetzner")],
  plans: [
    entry("n1", "Cloud VPS 10", { provider: "p1", vcpu: 4, ram_mb: 8192, disk_gb: 75, is_default: true }),
    entry("n2", "CX22", { provider: "p2", vcpu: 2, ram_mb: 4096, disk_gb: 40 }),
  ],
  regions: [entry("r1", "Nuremberg", { provider: "p1", is_default: true }), entry("r2", "Helsinki", { provider: "p2" })],
};

function serve(sent: unknown[], catalogs: object = CATALOGS) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/catalogs/") return Response.json(catalogs);
    if (request.method === "POST" && url.pathname === "/api/servers/") {
      sent.push(await request.json());
      return Response.json({ id: "new", version: 1 }, { status: 201 });
    }
    return url.pathname === "/api/clients/" || url.pathname === "/api/servers/" ? Response.json(page([])) : undefined;
  };
}

async function openCreate(catalogs?: object) {
  const user = userEvent.setup();
  const sent: unknown[] = [];
  renderApp("/servers", meWith("servers.view", "servers.manage"), serve(sent, catalogs));
  await user.click((await screen.findAllByRole("button", { name: /^(Create|New) server$/ }))[0]!);
  const form = within(await screen.findByRole("dialog", { name: "Create server" }));
  await user.type(form.getByLabelText(/^Label/), "demo-1");
  const create = () => user.click(form.getByRole("button", { name: "Create server" }));
  return { user, sent, form, create };
}

describe("the server form picks from the catalogs", () => {
  it("starts on the defaults and sends the chosen names with the plan's sizes", async () => {
    const { sent, form, create } = await openCreate();
    await waitFor(() => expect(form.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Cloud VPS 10"));
    expect(form.queryByRole("textbox", { name: "Provider" })).toBeNull();
    expect(form.queryByLabelText("RAM (MB)")).toBeNull(); // the plan says it
    expect(form.getByText("8 GB")).toBeVisible();
    expect(form.getByText("Ubuntu 24.04 LTS")).toBeVisible();
    await create();
    await waitFor(() => expect(sent).toEqual([{
      label: "demo-1", provider: "Contabo", plan: "Cloud VPS 10", region: "Nuremberg", os: "Ubuntu 24.04 LTS", vcpu: 4, ram_mb: 8192, disk_gb: 75,
    }]));
  });

  it("another provider drops the old plan, region and sizes", async () => {
    const { user, sent, form, create } = await openCreate();
    await waitFor(() => expect(form.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Cloud VPS 10"));
    await user.click(form.getByRole("combobox", { name: "Provider" }));
    await user.click(await screen.findByRole("option", { name: "Hetzner" }));
    expect(form.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Not set");
    await create();
    await waitFor(() => expect(sent).toEqual([{ label: "demo-1", provider: "Hetzner", os: "Ubuntu 24.04 LTS" }]));
  });

  it("offers a list of OS images once Settings keeps one", async () => {
    const { sent, form, create } = await openCreate({ ...CATALOGS, os_images: [entry("o1", "Debian 13", { is_default: true })] });
    await waitFor(() => expect(form.getByRole("combobox", { name: "Operating system" })).toHaveTextContent("Debian 13"));
    await create();
    await waitFor(() => expect(sent).toEqual([expect.objectContaining({ os: "Debian 13" })]));
  });

  it("with no entries yet, sizes can still be typed and the lists are added in Settings", async () => {
    const { form } = await openCreate({ providers: [], plans: [], regions: [] });
    expect(await form.findByRole("link", { name: "Add providers in Settings" })).toHaveAttribute("href", "/catalogs?list=providers");
    expect(form.getByLabelText("RAM (MB)")).toBeVisible();
  });
});
