import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { FRONTEND_ROOT } from "@/test/files";

import { ALERT_TEXTS, alertText, alertTextAr } from "./alertText";

const BACKEND = join(FRONTEND_ROOT, "../backend");
const python = (folder: string): string[] => readdirSync(join(BACKEND, folder), { withFileTypes: true }).filter((entry) => entry.name.endsWith(".py"))
  .map((entry) => readFileSync(join(BACKEND, folder, entry.name), "utf8"));
// a sentence is written over several lines: "one " f"two" is one text
const SOURCE = readdirSync(BACKEND, { withFileTypes: true }).filter((entry) => entry.isDirectory() && !["tests", "requirements", "core", "config"].includes(entry.name) && !entry.name.startsWith("."))
  .flatMap((entry) => python(entry.name)).join("\n").replace(/"\s*\n\s*(?:\)\s*\+\s*\(\s*)?f?"/g, "").replaceAll('\\"', '"');

const bare = (text: string | null) => text?.replace(/[\u2068\u2069]/g, "");

/** Agreed with the backend, and written in its own branch (server.access_added, server.access_not_removed). Once it is in this one, the test says to take it out here. */
const AWAITED = /^(?:\{s\} put|The) (?:the )?SSH key of /;

describe("the server's alert sentences in Arabic", () => {
  it("knows only sentences the server writes: a changed one fails here", () => {
    expect(SOURCE.length).toBeGreaterThan(100_000); // the scan bites
    const pieces = ALERT_TEXTS.flatMap(([en]) => en.split(/\||\{\w+(?::\w+)?\}/).filter((piece) => /[a-z]{2}/i.test(piece)).map((piece) => [en, piece] as const));
    expect(pieces.length).toBeGreaterThan(120);
    expect(pieces.filter(([en]) => AWAITED.test(en)).some(([, piece]) => !SOURCE.includes(piece))).toBe(true);
    expect(pieces.filter(([en, piece]) => !AWAITED.test(en) && !SOURCE.includes(piece)).map(([en, piece]) => `${piece} (${en})`)).toEqual([]);
  });

  it("keeps every value, and says each sentence in Arabic", () => {
    const places = (text: string) => [...text.matchAll(/\{\w+(?::\w+)?\}/g)].map((match) => match[0]).sort();
    for (const [en, ar] of ALERT_TEXTS) {
      expect(places(ar), en).toEqual(places(en));
      expect(ar, en).toMatch(/[ء-ي]/);
    }
  });

  it.each([
    ["The nightly backup of server demo-staging-1 (Khatwa staging) failed.", "النسخة الاحتياطية اليومية بتاعة سيرفر demo-staging-1 (Khatwa staging) فشلت."],
    ["Server demo-cedar-1 (Cedar Lane Courses) is down: the API health check has failed 14 checks in a row (timeout).", "سيرفر demo-cedar-1 (Cedar Lane Courses) واقع: فحص الـ API فشل 14 مرة ورا بعض (timeout)."],
    ["Server s-1 (Sample) is down: the website has failed 3 checks in a row since 2026-12-30 18:00 UTC (http 500).", "سيرفر s-1 (Sample) واقع: الموقع مردّش 3 مرات ورا بعض من 2026-12-30 18:00 بتوقيت UTC (http 500)."],
    ["The agent of server demo-foxglove-1 (Foxglove Classes) has not reported for 27 minutes.", "الإيجنت بتاع سيرفر demo-foxglove-1 (Foxglove Classes) مبعتش تقرير من 27 دقيقة."],
    ["No monthly report from client Sample Client 01 for 2026-11 yet (it was due on the 3rd). Check its server's agent.", "العميل Sample Client 01 لسه مبعتش تقرير نوفمبر 2026 (كان ميعاده يوم 3 في الشهر). راجع الإيجنت على سيرفره."],
    ["Consider suspending Sample Client 01: invoice DEMO-SEED-0002 is 33 days overdue.", "فكّر في إيقاف Sample Client 01: الفاتورة DEMO-SEED-0002 متأخرة 33 يوم."],
    ["The provider renewal of server s-1 (Sample) is in 2 days (2027-01-01).", "تجديد سيرفر s-1 (Sample) عند المزوّد بعد يومين (1 يناير 2027)."],
    ["Pending security updates on server s-1 (Sample) for at least 7 days.", "تحديثات أمان مستنية على سيرفر s-1 (Sample) من 7 أيام على الأقل."],
    ["Disk (fullest mount) on server s-1 (Sample) is 91 % (critical: at least 90 %).", "التخزين (أكتر قسم مليان) على سيرفر s-1 (Sample): 91 % (الحد الحرج 90 %)."],
    ["Deployment of v1.4.0 to server s-1 (Sample) finished, but the server did not report v1.4.0 within 10 minutes (it reports nothing).", "نشر v1.4.0 على سيرفر s-1 (Sample) خلص، بس السيرفر مأكدش v1.4.0 في 10 دقايق (مبلّغش بحاجة)."],
  ])("says %s", (en, ar) => {
    expect(bare(alertTextAr(en))).toBe(ar);
    expect(alertText(en, "en")).toBe(en);
  });

  it.each([
    ["Sample Owner", "Sample Engineer", "sample-prod-1"], ["owner@example.test", "Sample (Ops) Jr.", "sample-prod-1 (Sample Client)"], ["مالك تجريبي", "مهندس (تجريبي)", "sample.prod.1"],
  ])("says who put whose key where, whatever the names hold: %s, %s, %s", (who, person, server) => {
    const arabic = alertTextAr(`${who} put the SSH key of ${person} (SHA256:Example+Fingerprint/0) on the server ${server}. Did you expect it? Then mark this as seen. If not: remove the key on the server's page now, and change your panel password.`);
    // each value whole, in its own direction
    for (const value of [who, person, "SHA256:Example+Fingerprint/0", server]) expect(arabic).toContain(`\u2068${value}\u2069`);
    expect(arabic).not.toMatch(/expect|remove|password/);
  });

  it.each(["Sample Engineer", "Sample (Ops) Jr.", "مهندس (تجريبي)", "somebody who is not on the list"])("says whose key did not come off: %s", (person) => {
    const arabic = alertTextAr(`The SSH key of ${person} (SHA256:Example+Fingerprint/0) was to come off the server sample.prod-1 (Sample), and that is not done: this person may still be able to log in there. Open the server's page, read its keys again and remove the key once more.`);
    expect(arabic).toContain(person === "somebody who is not on the list" ? "بتاع حد مش في القايمة (" : `بتاع \u2068${person}\u2069 (`);
    for (const value of ["SHA256:Example+Fingerprint/0", "sample.prod-1 (Sample)"]) expect(arabic).toContain(`\u2068${value}\u2069`);
    expect(arabic).not.toMatch(/somebody|come off|remove/);
  });

  it.each(["Sample Engineer", "Sample (Ops) Jr.", "somebody who is not on the list"])("the same on an archived server, where the panel cannot go: %s", (person) => {
    const arabic = alertTextAr(`The SSH key of ${person} (SHA256:Example+Fingerprint/0) was to come off the server sample.prod-1, and that is not done: this person may still be able to log in there. The panel does not connect to an archived server. If the machine still runs, restore the server in the panel and remove the key again, or delete its line on the machine. If it is gone, mark this as seen.`);
    expect(arabic).toContain(person === "somebody who is not on the list" ? "بتاع حد مش في القايمة (" : `بتاع \u2068${person}\u2069 (`);
    expect(arabic).toContain("متأرشف");
    expect(arabic).not.toContain("اقرا مفاتيحه تاني"); // the other ending
    expect(arabic).not.toMatch(/somebody|come off|archived/);
  });

  it("leaves a sentence it does not know as the server sent it", () => {
    for (const text of ["Something new happened on server s-1.", "A thing nobody named on server s-1.", "The provider renewal of server s-1 is in some days."]) {
      expect(alertTextAr(text)).toBeNull();
      expect(alertText(text, "ar")).toBe(text);
    }
  });
});
