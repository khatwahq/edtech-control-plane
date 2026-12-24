import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { activityText, areaOf } from "./activityText";

const catalog = readFileSync(resolve(import.meta.dirname, "../../../../../backend/audit/catalog.py"), "utf8");
const keys = [...catalog.matchAll(/_register\(\s*"([^"]+)"/g)].map((m) => m[1] as string);

describe("the Activity tab's line text", () => {
  it("reads the catalog", () => expect(keys.length).toBeGreaterThan(200));

  it("gives every catalog action an Arabic sentence, never its English label or raw key", () => {
    for (const key of keys) {
      const line = activityText({ action: key, action_label: `English label of ${key}`, details: {} }, "ar");
      expect(/[\u0600-\u06FF]/.test(line), key).toBe(true);
      expect(line, key).not.toContain("English label");
    }
  });

  it("falls back to the label, then the key, for an action the catalog does not know", () => {
    expect(activityText({ action: "x.unknown", action_label: "Something new", details: {} }, "ar")).toBe("Something new");
    expect(activityText({ action: "x.unknown", details: {} }, "en")).toBe("x.unknown");
  });

  it("names the server on a deploy line: the board's «bluebird-staging-1 deployed v1.3.1»", () => {
    const event = { action: "deployment.verified", action_label: "Deployment verified", details: { server_id: "s1", tag: "v1.3.1" } };
    const servers = [{ id: "s1", label: "bluebird-staging-1" }];
    expect(activityText(event, "en", { servers })).toBe("bluebird-staging-1 deployed v1.3.1");
    expect(activityText(event, "ar", { servers })).toBe("bluebird-staging-1 اتنشر عليه v1.3.1");
    expect(activityText(event, "en")).toBe("Deployed v1.3.1"); // a server not in the list: the line without a name
  });

  it("uses the board's wording with the invoice number", () => {
    const event = { action: "finance.invoice_overdue", action_label: "Invoice overdue", details: { number: "INV-0021" } };
    expect(activityText(event, "ar")).toBe("الفاتورة INV-0021 بقت متأخرة");
    expect(activityText(event, "en")).toBe("Invoice INV-0021 became overdue");
  });

  it("puts every action in at most one area", () => {
    expect(areaOf("finance.payment_recorded")).toBe("money");
    expect(areaOf("deployment.verified")).toBe("platform");
    expect(areaOf("users.invited")).toBe("people");
    expect(areaOf("clients.contact_added")).toBe("people");
    expect(areaOf("clients.updated")).toBeNull();
  });
});
