import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { actionsSaying, AUDIT_SENTENCES, auditSentence } from "./auditSentences";

const catalog = readFileSync(resolve(import.meta.dirname, "../../../backend/audit/catalog.py"), "utf8");
const keys = [...catalog.matchAll(/_register\(\s*"([^"]+)"/g)].map((match) => match[1]!);
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("what an audit event says", () => {
  it("has a sentence for every action of the catalog", () => {
    expect(keys.length).toBeGreaterThan(200);
    expect(keys.filter((key) => !(key in AUDIT_SENTENCES))).toEqual([]);
  });

  it("uses the same values in both languages, always in a part that can be left out, and no engineer's words", () => {
    for (const [key, pair] of Object.entries(AUDIT_SENTENCES)) {
      const [en, ar] = pair;
      expect(places(ar), key).toEqual(places(en));
      expect(ar, key).toMatch(/[\u0600-\u06FF]/);
      for (const text of pair) {
        expect(places(text.replace(/\[[^\]]*\]/g, "")), key).toEqual([]);
        expect(text.replace(/\[[^\]]*\]/g, "").trim(), key).not.toMatch(/ {2}|[:(]$/);
        expect(text, key).not.toMatch(/\b(SSH|TOTP|host.key|step.up|bootstrap|endpoint|digest|registry|artifact)\b/i);
      }
    }
  });

  it("puts the values in, and leaves out the part whose value is not known", () => {
    expect(auditSentence("servers.created", "en", { t: "bluebird-1" })).toBe("Added the server bluebird-1");
    expect(auditSentence("servers.created", "ar", {})).toBe("ضاف السيرفر");
    expect(auditSentence("deployment.requested", "en", { tag: "v1.3.1" })).toBe("Asked to deploy v1.3.1");
    expect(auditSentence("finance.fx_rate_set", "en", { from_currency: "USD", month: "Dec 2026" })).toBe("Entered the exchange rate for Dec 2026");
    expect(auditSentence("clients.updated", "ar", { t: "Bluebird" }, (value) => `<${value}>`)).toBe("عدّل بيانات العميل <Bluebird>");
    expect(auditSentence("no.such", "en", {})).toBeNull();
    expect(auditSentence("constructor", "en", {})).toBeNull();
  });

  it("never reads a value as a template", () => {
    expect(auditSentence("servers.created", "en", { t: "[{tag}] $& {t}" })).toBe("Added the server [{tag}] $& {t}");
  });

  it("finds the actions by their Arabic words, however the letters are typed", () => {
    const all = () => true;
    expect(actionsSaying("مصروف", "ar", all)).toEqual(expect.arrayContaining(["finance.expense_recorded", "finance.expense_reversed"]));
    expect(actionsSaying("اصدر الفاتوره", "ar", all)).toEqual(["finance.invoice_issued"]);
    expect(actionsSaying("مصروف", "ar", (action) => action === "finance.expense_recorded")).toEqual(["finance.expense_recorded"]);
    expect(actionsSaying("م", "ar", all)).toEqual([]);
  });
});
