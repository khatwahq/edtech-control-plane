import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { STATUS_NAMES_AR, statusName, statusText } from "./statusRows";

const backend = (file: string) => readFileSync(resolve(process.cwd(), "../backend/monitoring", file), "utf8");
const plain = (text: string) => statusText(text, "ar").replace(/[\u2068\u2069]/g, "");

describe("the Arabic of the server's own status words", () => {
  it("names every value of status.py and every rule of rules.py", () => {
    const rows = backend("status.py");
    const names = [
      ...[...rows.matchAll(/rule_row\(\s*ctx,\s*"\w+",\s*"\w+",\s*"([^"]+)"/g)].map((match) => match[1]!),
      ...[...rows.matchAll(/info_row\(\s*ctx,\s*"\w+",\s*"([^"]+)"/g)].map((match) => match[1]!),
      ...[...rows.matchAll(/\bRow\(\s*"\w+",\s*"([^"]+)"/g)].map((match) => match[1]!),
      ...[...rows.matchAll(/probes\.\w+: \("([^"]+)"/g)].map((match) => match[1]!),
      ...[...rows.matchAll(/\("(?:nightly|offsite|predeploy)", "([^"]+)"/g)].map((match) => match[1]!),
    ];
    const rules = [...backend("rules.py").matchAll(/\bRule\(\s*"\w+",\s*"([^"]+)"/g)].map((match) => match[1]!);
    expect(names.length).toBeGreaterThan(50);
    expect(rules).toHaveLength(28);
    expect([...new Set([...names, ...rules])].filter((name) => !Object.hasOwn(STATUS_NAMES_AR, name))).toEqual([]);
  });

  it.each([
    ["failing (3 in a row)", "بيفشل (3 ورا بعض)"],
    ["89 days left", "باقي 89 يوم"],
    ["1 days left", "باقي يوم"],
    ["2 days left", "باقي يومين"],
    ["in 9 days", "بعد 9 أيام"],
    ["2 min ago", "من دقيقتين"],
    ["5 h ago (failed)", "من 5 ساعات (فشلت)"],
    ["2.5 h ago", "من 2.5 ساعة"],
    ["2.1 GB free of 8 GB · swap 0 B of 2 GB", "فاضي 2.1 GB من 8 GB · swap 0 B من 2 GB"],
    ["60 GB used of 80 GB on /", "مستخدم 60 GB من 80 GB على /"],
    ["1 min 0.4 · 5 min 0.5 · 15 min 0.4 · 4 cores", "دقيقة 0.4 · 5 دقايق 0.5 · 15 دقيقة 0.4 · 4 كور"],
    ["12 of 100 · active 3 · idle 8 · idle in transaction 1", "12 من 100 · نشطة 3 · ساكنة 8 · واقفة جوه عملية 1"],
    ["recorded 25 Dec 2026, 17:19 Cairo time", "اتسجّل 25 ديسمبر 2026، 17:19 بتوقيت القاهرة"],
    ["10 Feb 2027 · Contabo", "10 فبراير 2027 · Contabo"],
    ["version 3 · expires 1 Jun 2027 (176 days left) · 12 features enabled", "نسخة 3 · بينتهي 1 يونيو 2027 (باقي 176 يوم) · 12 ميزة شغّالة"],
    ["last live report 7 Dec 2026, 11:58 Cairo time · the agent reports every 60 s", "آخر تقرير مباشر 7 ديسمبر 2026، 11:58 بتوقيت القاهرة · الإيجنت بيبعت تقرير كل 60 ثانية"],
    ["celery: 200 MB of 512 MB", "celery: 200 MB من 512 MB"],
    ["12 s behind", "متأخرة بـ 12 ثانية"],
    ["3 failures", "3 مرات فشل"],
    ["images 6.4 GB · volumes 4.1 GB · build cache 819.2 MB", "الـ images 6.4 GB · الـ volumes 4.1 GB · كاش البناء 819.2 MB"],
    // what someone typed, a name and an address stay as they came
    ["Moving the disk", "Moving the disk"],
    ["https://a.example.test/ · HTTP 200 · 180 ms", "https://a.example.test/ · HTTP 200 · 180 ms"],
    ["—", "—"],
    ["", ""],
  ])("writes %s", (en, ar) => {
    expect(plain(en)).toBe(ar);
    expect(statusText(en, "en")).toBe(en);
  });

  it("leaves an unknown name as it came", () => {
    expect(statusName("New value", "ar")).toBe("New value");
    expect(statusName("CPU usage", "en")).toBe("CPU usage");
  });
});
