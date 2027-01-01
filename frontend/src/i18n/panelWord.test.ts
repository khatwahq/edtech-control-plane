import { describe, expect, it } from "vitest";

import { countedAr } from "@/components/crm/countedNoun";
import { AI_AR } from "@/features/khatwa-ai/text";

import { ALERT_KIND_TITLES } from "./alertKinds";
import { ar } from "./ar";
import { AUDIT_ACTION_AR } from "./auditActions";
import { BOARD_AR } from "./designBoards";
import { FINANCE_PAGE_AR } from "./designBoardsFinancePage";

const words = Object.entries({ ...FINANCE_PAGE_AR, ...AI_AR, ...BOARD_AR });

const sources = import.meta.glob<string>(["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}"], { eager: true, query: "?raw", import: "default" });

describe("one Arabic word for one thing", () => {
  it("the dropped words do not come back: «لايف», «المزايا», «سجل النشر», «اللوحة», «حاول تاني», «نسخة احتياطية» and the rest stand in every file", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(300);
    const dropped = /تشغيل الفعلي|فعليًا|شغّال فعلي|مميزات|تاريخ عمليات النشر|بانل|سجل التدقيق|جرّ?ب تاني|باك أب|داتا تجريبية|الداتا التجريبية|بيانات (?:ال)?ديمو|بيانات التجربة|النقل للايف|الـ slug|(?<!ان)شغال|"Deploy history"/g;
    expect(Object.entries(sources).flatMap(([file, text]) => [...text.matchAll(dropped)].map(([word]) => `${file}: ${word}`))).toEqual([]);
  });

  it("the audit log's names say «نشر», «تجربة» and «المزايا», never in English", () => {
    expect(Object.values(AUDIT_ACTION_AR).filter((text) => /deploy|dry-run|features/i.test(text))).toEqual([]);
  });

  it("the panel is «اللوحة»", () => {
    expect(words.filter(([, arabic]) => arabic.includes("بانل"))).toEqual([]);
  });

  it("an Owner is «المالك», never «الأونر» and never in English", () => {
    const texts = [...words.map(([, arabic]) => arabic), ...Object.values(ar), ...Object.values(ALERT_KIND_TITLES).map((title) => title.ar)];
    expect(texts.filter((arabic) => /أونر|\bOwners?\b/.test(arabic))).toEqual([]);
  });

  it("a deployment is «عملية نشر», not an installation, and counts by the number", () => {
    expect(words.filter(([english, arabic]) => /deploy/i.test(english) && /تركيب[ةا]|تركيبت/.test(arabic))).toEqual([]);
    expect([1, 2, 3, 11].map((count) => countedAr("deployments", count))).toEqual(["1 عملية نشر", "عمليتين نشر", "3 عمليات نشر", "11 عملية نشر"]);
  });

  it("a contract is «اتمضى»; «اتوقّع» is a file's signature, and also «expected»", () => {
    const contract = ["Signed on", "Signed on · section", "Leave empty if it is not signed yet.", "It is in force, but no signing date was recorded.",
      "The default a new contract starts from. A signed contract keeps the share it was signed with."];
    for (const key of contract) {
      const arabic = FINANCE_PAGE_AR[key] ?? BOARD_AR[key];
      expect(arabic, key).toMatch(/مض/);
      expect(arabic, key).not.toMatch(/توق/);
    }
    expect(words.filter(([english, arabic]) => /contract/i.test(english) && /توقّع|توقيع/.test(arabic)).map(([english]) => english)).toEqual([]);
  });

  it("Edit is one word on every button", () => {
    expect([BOARD_AR["Edit"], BOARD_AR["Edit · section"], AI_AR["Edit"]]).toEqual(["عدّل", "عدّل", "عدّل"]);
  });

  it("Add is «ضيف», and a button's name stands in «»", () => {
    expect(words.filter(([, arabic]) => /(^|\s)أضف\s/.test(arabic) || /"[ء-ي]/.test(arabic))).toEqual([]);
    expect(BOARD_AR["What you see after Apply"]).toBe("اللي هتشوفه بعد «طبّق»");
  });
});
