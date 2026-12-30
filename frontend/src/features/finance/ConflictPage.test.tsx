import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { formatMinorUnits, short } from "./format";
import type { Conflict } from "./financeApi";

/** Invented data only: "Client A", made-up amounts in XXX, made-up hashes. */
const KEPT_SHA = "a".repeat(12) + "1".repeat(52);
const OTHER_SHA = "b".repeat(12) + "2".repeat(52);
const KEY = "sha256:" + "c".repeat(12) + "3".repeat(52);

const CONFLICT: Conflict = {
  id: "r1",
  client: { id: "c1", name: "Client A", slug: "client-a" },
  period: "2026-12",
  report_version: 1,
  state: "open",
  version: 1,
  newer_version: null,
  replaced_by: null,
  invoiced: false,
  totals_visible: true,
  kept: {
    id: "r1", state: "accepted", server: "s1", received_at: "2027-01-02T10:00:00Z", signed_by: KEY, payload_sha256: KEPT_SHA,
    totals: [
      { currency: "XXX", method: "INSTAPAY", paid_count: 2, paid_minor: 31337, exponent: 2 },
      { currency: "XXX", method: "WALLET", paid_count: 1, paid_minor: 4242, exponent: 2 },
    ],
  },
  candidates: [
    {
      id: "k1", state: "open", server: "s1", received_at: "2027-01-02T11:30:00Z", signed_by: KEY, payload_sha256: OTHER_SHA,
      totals: [
        { currency: "XXX", method: "INSTAPAY", paid_count: 3, paid_minor: 99999, exponent: 2 },
        { currency: "XXX", method: "WALLET", paid_count: 1, paid_minor: 4242, exponent: 2 },
      ],
    },
  ],
};

const MANAGER = meWith("finance.view", "finance.manage");
const READER = meWith("finance.view");
type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function serve(conflict: Conflict = CONFLICT, override: Handler = () => undefined): Handler {
  return async (request, url) => {
    const answer = await override(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/finance/conflicts/r1/" && request.method === "GET") return Response.json(conflict);
    return undefined;
  };
}

function rows() {
  return within(screen.getByRole("table", { name: "Reports side by side" })).getAllByRole("row");
}

describe("Resolve conflict: the comparison", () => {
  it("shows the kept report and the candidate side by side, in Cairo time, with short keys and hashes", async () => {
    renderApp("/finance/conflicts/r1", READER, serve());
    expect(await screen.findByRole("heading", { name: "Resolve conflict", level: 1 })).toBeVisible();
    expect(screen.getByText("Client A · Dec 2026 · version 1")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Kept report" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Candidate 1" })).toBeVisible();
    const received = rows().find((row) => row.textContent?.includes("Received (Cairo)"))!;
    expect(received).toHaveTextContent("2 Jan 2027, 12:00");
    expect(received).toHaveTextContent("2 Jan 2027, 13:30");
    expect(rows().find((row) => row.textContent?.includes("Signed by key"))).toHaveTextContent("cccccccccccc");
    expect(rows().find((row) => row.textContent?.includes("Content fingerprint"))).toHaveTextContent("aaaaaaaaaaaa");
  });

  it("marks the differing rows, and only those", async () => {
    renderApp("/finance/conflicts/r1", READER, serve());
    await screen.findByRole("table", { name: "Reports side by side" });
    const marked = rows().filter((row) => row.hasAttribute("data-differs")).map((row) => within(row).getByRole("rowheader").textContent);
    expect(marked).toEqual(["Received (Cairo)Differs", "Content fingerprintDiffers", "InstaPay · XXXDiffers"]);
    const instapay = rows().find((row) => row.textContent?.includes("InstaPay · XXX"))!;
    expect(instapay).toHaveTextContent("313.37 (2 paid)");
    expect(instapay).toHaveTextContent("999.99 (3 paid)");
    expect(screen.getByText("3 differences")).toBeVisible();
  });

  it("without the business metrics permission the totals are not shown, and it says why", async () => {
    const hidden = {
      ...CONFLICT, totals_visible: false,
      kept: { ...CONFLICT.kept, totals: undefined }, candidates: [{ ...CONFLICT.candidates[0]!, totals: undefined }],
    };
    renderApp("/finance/conflicts/r1", READER, serve(hidden));
    expect(await screen.findByText(/The totals are a client's sales/)).toBeVisible();
    expect(screen.queryByText(/313\.37/)).toBeNull();
  });

  it("a finance reader sees the comparison but no Use this version", async () => {
    renderApp("/finance/conflicts/r1", READER, serve());
    await screen.findByRole("heading", { name: "Kept report" });
    expect(screen.queryByRole("button", { name: /Use this version/ })).toBeNull();
  });

  it("is closed without finance.view, whatever else is held", async () => {
    renderApp("/finance/conflicts/r1", meWith("finance.manage", "alerts.view", "clients.business_metrics"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
  });

  it("offers no export, copy or print", async () => {
    renderApp("/finance/conflicts/r1", MANAGER, serve());
    await screen.findByRole("heading", { name: "Kept report" });
    for (const name of [/export/i, /download/i, /copy/i, /print/i, /csv/i]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
      expect(screen.queryByRole("link", { name })).toBeNull();
    }
  });

  it("formats minor units without floats", () => {
    expect(formatMinorUnits(31337, 2)).toBe("313.37");
    expect(formatMinorUnits(5, 2)).toBe("0.05");
    expect(formatMinorUnits(123456789, 3)).toBe("123,456.789");
    expect(formatMinorUnits(-1000, 0)).toBe("-1,000");
    expect(short("sha256:0123456789abcdef")).toBe("0123456789ab");
  });
});

describe("Resolve conflict: Use this version", () => {
  it("confirms in the sheet, then asks for the step-up, then resolves on the version shown", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    let resolved = false;
    renderApp("/finance/conflicts/r1", MANAGER, serve(CONFLICT, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/finance/conflicts/r1/resolve/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "finance.report_resolve" });
        bodies.push(await request.json());
        resolved = true;
        return Response.json({ ...CONFLICT, state: "resolved" });
      }
      if (url.pathname === "/api/finance/conflicts/r1/" && resolved) {
        return Response.json({ ...CONFLICT, state: "resolved", kept: { ...CONFLICT.kept, state: "rejected" }, replaced_by: "r2",
          candidates: [{ ...CONFLICT.candidates[0]!, state: "chosen" }] });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Use this version: Candidate 1" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Use this version\?/ }));
    expect(dialog.getByText(/becomes the one that counts for this version/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Use this version" }));
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Choose the right one of two conflicting monthly reports");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(bodies).toEqual([{ choice: "k1", version: 1 }]));
    expect(proofs).toEqual([{ purpose: "finance.report_resolve", code: "123456" }]);
    expect(await screen.findByText("Resolved")).toBeVisible();
    expect(screen.getByText(/A candidate was chosen: it now counts for this version\./)).toBeVisible();
    expect(screen.queryByRole("button", { name: /Use this version/ })).toBeNull();
    // the chosen report is the one marked as counting now; the old kept one is not
    expect(screen.getByRole("columnheader", { name: /Candidate 1/ })).toHaveTextContent("Counts now");
    expect(screen.getByRole("columnheader", { name: /Kept report/ })).toHaveTextContent("Not used");
    expect(screen.getByText(/A finance manager has chosen the report that counts\./)).toBeVisible();
    expect(screen.queryByText(/The kept report counts until/)).toBeNull();
  });

  it("keeping the first report sends the choice kept", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/finance/conflicts/r1", MANAGER, serve(CONFLICT, async (request, url) => {
      if (url.pathname === "/api/finance/conflicts/r1/resolve/") {
        bodies.push(await request.json());
        return Response.json({ ...CONFLICT, state: "resolved" });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Use this version: Kept report" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Use this version\?/ }));
    expect(dialog.getByText("The kept report stays the one that counts for this month.")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Use this version" }));
    await waitFor(() => expect(bodies).toEqual([{ choice: "kept", version: 1 }]));
  });

  it("a 409 conflict_outdated is said in its own words", async () => {
    const user = userEvent.setup();
    renderApp("/finance/conflicts/r1", MANAGER, serve(CONFLICT, (_request, url) =>
      url.pathname === "/api/finance/conflicts/r1/resolve/" ? apiError(409, "conflict_outdated") : undefined));
    await user.click(await screen.findByRole("button", { name: "Use this version: Candidate 1" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Use this version\?/ }));
    await user.click(dialog.getByRole("button", { name: "Use this version" }));
    const said = await dialog.findByRole("alert");
    expect(said).toHaveTextContent("A newer version of this month's report has already settled the numbers");
  });

  it("a 409 stale_version is said in its own words, and the page reloads the conflict", async () => {
    const user = userEvent.setup();
    let reads = 0;
    renderApp("/finance/conflicts/r1", MANAGER, serve(CONFLICT, (request, url) => {
      if (url.pathname === "/api/finance/conflicts/r1/resolve/") return apiError(409, "stale_version", { version: 3 });
      if (url.pathname === "/api/finance/conflicts/r1/" && request.method === "GET") reads += 1;
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Use this version: Candidate 1" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Use this version\?/ }));
    await user.click(dialog.getByRole("button", { name: "Use this version" }));
    const said = await dialog.findByRole("alert");
    expect(said).toHaveTextContent("while you were deciding. Nothing was changed.");
    await waitFor(() => expect(reads).toBeGreaterThan(1));
  });

  it("a newer version leaves only the kept report to choose, and says so", async () => {
    renderApp("/finance/conflicts/r1", MANAGER, serve({ ...CONFLICT, newer_version: 2 }));
    expect(await screen.findByText(/Version 2 of this month has already settled the numbers/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Use this version: Candidate 1" })).toBeDisabled();
    expect(screen.queryByText(/The kept report counts until/)).toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use this version: Kept report" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Use this version\?/ }));
    expect(dialog.getByText("The conflict is closed. Version 2 still counts for this month.")).toBeVisible();
    expect(dialog.queryByText(/stays the one that counts/)).toBeNull();
  });

  it("an invoiced month is said before the person confirms", async () => {
    const user = userEvent.setup();
    renderApp("/finance/conflicts/r1", MANAGER, serve({ ...CONFLICT, invoiced: true }));
    await user.click(await screen.findByRole("button", { name: "Use this version: Candidate 1" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Use this version\?/ }));
    expect(dialog.getByText(/This month is already invoiced. The invoice is not changed/)).toBeVisible();
  });

  it("reads in Arabic: the page, a differing total, the choice and a refusal", async () => {
    const user = userEvent.setup();
    renderApp("/finance/conflicts/r1", { ...MANAGER, language: "ar" }, serve(CONFLICT, (_request, url) =>
      url.pathname === "/api/finance/conflicts/r1/resolve/" ? apiError(409, "conflict_closed") : undefined));
    expect(await screen.findByRole("heading", { name: "حل التعارض", level: 1 })).toBeVisible();
    const instapay = within(screen.getByRole("table", { name: "التقارير جنب بعض" })).getByRole("row", { name: /إنستاباي/ });
    expect(instapay).toHaveTextContent("مختلف");
    expect(instapay).toHaveTextContent(/313\.37.*عدد المدفوعات/);
    await user.click(screen.getByRole("button", { name: /^استخدم النسخة دي: التقرير المختلف/ }));
    const sheet = within(await screen.findByRole("dialog", { name: "تستخدم النسخة دي؟" }));
    await user.click(sheet.getByRole("button", { name: "استخدم النسخة دي" }));
    expect(await sheet.findByRole("alert")).toHaveTextContent("التعارض ده محلول خلاص. مفيش حاجة اتغيّرت.");
  });

  it("a conflict that does not exist says so", async () => {
    renderApp("/finance/conflicts/r1", MANAGER, serve(CONFLICT, (_request, url) =>
      url.pathname === "/api/finance/conflicts/r1/" ? apiError(404, "not_found") : undefined));
    expect(await screen.findByText("This conflict does not exist")).toBeVisible();
  });
});
