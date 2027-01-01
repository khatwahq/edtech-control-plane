import { formatDayIn } from "@/lib/datetime";

import type { Language } from "./core";

/**
 * Arabic for what the server writes on a server's status page (backend/monitoring/status.py and the rule names of
 * monitoring/rules.py): the name of each value, and the values and detail lines, which are short English phrases with
 * numbers in them. Anything not listed (a container's name, an address, a reason someone typed) stays as it came.
 * statusRows.test.ts reads both backend files and fails when a name has no Arabic.
 */
export const STATUS_NAMES_AR: Record<string, string> = {
  // overview
  "API health check": "فحص الـ API", Website: "الموقع", Dashboard: "لوحة التحكم", "TLS certificate": "شهادة TLS",
  "Agent report": "تقرير الإيجنت", "Provider renewal": "التجديد عند المزوّد",
  // infrastructure
  "CPU usage": "استخدام المعالج", "Memory usage": "استخدام الميموري", "Disk usage (fullest mount)": "استخدام التخزين (أكتر قسم مليان)",
  "Inodes (fullest mount)": "عدد الملفات inodes (أكتر قسم مليان)", "Disk busy (top disk)": "انشغال الديسك (أكتر ديسك)",
  "Network traffic (in + out)": "حركة الشبكة (داخل + خارج)", "Load per core": "الضغط على كل كور", "Server uptime": "السيرفر شغّال من",
  "Operating system": "نظام التشغيل", "Platform containers running": "الـ containers الشغّالة", "Container restarts (24 h)": "إعادة تشغيل الـ containers (24 ساعة)",
  "Container memory (closest to its limit)": "ميموري الـ containers (الأقرب لحده)", "Docker disk use": "تخزين Docker",
  // database
  "Unapplied migrations": "تحديثات قاعدة بيانات متنفذتش", "Database connection": "الاتصال بقاعدة البيانات", "Response time": "زمن الرد",
  "Connections used of the maximum": "الاتصالات المستخدمة من الحد الأقصى", "Long-running queries": "استعلامات طويلة",
  "Cache hit ratio": "نسبة القراءة من الكاش", "Deadlocks (24 h)": "تعارضات deadlock (24 ساعة)", "Locks waiting": "استعلامات مستنية locks",
  "Oldest open transaction": "أقدم عملية مفتوحة", "Database size": "حجم قاعدة البيانات",
  // app and errors
  "Requests per minute (last hour)": "الطلبات في الدقيقة (آخر ساعة)", "p95 latency (last hour)": "زمن الرد p95 (آخر ساعة)",
  "Mean latency (last hour)": "متوسط زمن الرد (آخر ساعة)", "Active sessions": "جلسات نشطة",
  "5xx server errors (last hour)": "أخطاء السيرفر 5xx (آخر ساعة)", "Unexpected exceptions (last hour)": "أخطاء مش متوقعة (آخر ساعة)",
  "Timeouts and cancelled requests (last hour)": "طلبات وقفت أو اتلغت (آخر ساعة)", "4xx request errors (last hour)": "أخطاء الطلبات 4xx (آخر ساعة)",
  // security
  "Pending security updates": "تحديثات أمان مستنية", "Reboot required": "محتاج إعادة تشغيل", "Ports open to the world": "بورتات مفتوحة على الإنترنت",
  "Firewall (ufw)": "الفايروول (ufw)", "SSH sign-in failures (last hour)": "محاولات دخول SSH فاشلة (آخر ساعة)",
  "Addresses banned by fail2ban": "عناوين محظورة من fail2ban", "Failed sign-ins to the platform (last hour)": "محاولات دخول فاشلة على المنصة (آخر ساعة)",
  "Accounts locked (last hour)": "حسابات اتقفلت (آخر ساعة)",
  // backups and deploy
  "Nightly backup": "النسخة الاحتياطية اليومية", "Off-site copy": "النسخة الخارجية", "Pre-deploy backup": "نسخة ما قبل النشر",
  "Installed version (panel record)": "الإصدار المتسجّل في اللوحة", "Version reported by the server": "الإصدار اللي السيرفر بيبلّغ بيه",
  "Features file": "ملف المزايا",
  // jobs and runtime
  "Tasks waiting in queues": "مهام مستنية", "Tasks failed (last hour)": "مهام فشلت (آخر ساعة)", "Scheduler last run": "آخر تشغيل للمجدول",
  Redis: "Redis", nginx: "nginx", "Certificate renewal timer": "مؤقت تجديد الشهادة", "Clock offset": "فرق الساعة", Maintenance: "الصيانة",
  // the rules of the Alert limits tab
  CPU: "المعالج", Memory: "الميموري", "Disk (fullest mount)": "التخزين (أكتر قسم مليان)", "Disk busy": "انشغال الديسك",
  "Containers not running": "containers مش شغّالة", "Container memory of its limit": "ميموري الـ container من حده", "Database not connected": "قاعدة البيانات مش متصلة",
  "Database response": "زمن رد قاعدة البيانات", "Database connections of max": "اتصالات قاعدة البيانات من الحد الأقصى", "Database cache hit ratio": "نسبة كاش قاعدة البيانات",
  "Backup role not dedicated": "النسخ الاحتياطي مالوش مستخدم خاص", "Backup session running": "جلسة النسخ الاحتياطي شغّالة", "Backup session past its ceiling": "جلسة النسخ الاحتياطي عدّت حدها",
  "5xx share (last hour)": "نسبة أخطاء 5xx (آخر ساعة)", "Timeouts and cancelled (last hour)": "طلبات وقفت أو اتلغت (آخر ساعة)", "Celery tasks failed (last hour)": "مهام فشلت (آخر ساعة)",
  "Unexpected public port": "بورت مفتوح مش متوقع",
};

/** The values and the parts of a detail line, "{x}" standing for what the server fills in. The first that fits wins. */
const PHRASES: [en: string, ar: string][] = [
  // values
  ["no probe target", "مفيش عنوان نفحصه"], ["not probed yet", "لسه متفحصش"], ["failing ({n} in a row)", "بيفشل ({n} ورا بعض)"], ["answering", "بيرد"],
  ["not checked yet", "لسه متراجعش"], ["could not be read", "مقدرناش نقراها"], ["{n} days left", "باقي {n} يوم"], ["no report yet", "لسه مفيش تقرير"],
  ["not recorded", "مش متسجّل"], ["not reported", "مبلّغش بيه"], ["passed", "فات ميعاده"], ["today", "النهارده"], ["tomorrow", "بكرة"], ["yesterday", "امبارح"], ["in {n} days", "بعد {n} يوم"],
  ["none open", "مفيش مفتوح"], ["none reported", "مفيش تقارير"], ["none", "مفيش"], ["unknown", "مش معروف"], ["yes", "أيوه"], ["no", "لأ"],
  ["not connected", "مش متصل"], ["connected", "متصل"], ["inactive", "مقفول"], ["active", "شغّال"], ["up", "شغّال"], ["down", "واقف"], ["enabled", "شغّال"], ["disabled", "مقفول"],
  ["{t} ago (failed)", "من {t} (فشلت)"], ["{t} ago", "من {t}"], ["{n} s ahead", "سابقة بـ {n} ثانية"], ["{n} s behind", "متأخرة بـ {n} ثانية"],
  ["{n} failures", "{n} مرات فشل"], ["{n} req/min", "{n} طلب في الدقيقة"], ["not in maintenance", "مش في الصيانة"], ["in maintenance", "في الصيانة"], ["valid", "ساري"], ["expired", "مدته خلصت"], ["missing", "مش موجود"], ["invalid", "مش صالح"],
  // detail lines
  ["no domain recorded", "مفيش دومين متسجّل"], ["error: {x}", "الخطأ: {x}"], ["expires {d} ({n} days left)", "بينتهي {d} (باقي {n} يوم)"], ["expires {d}", "بتنتهي {d}"],
  ["not covered: {x}", "مش شاملة: {x}"], ["covers the four names", "شاملة الأربع أسماء"], ["the agent reports every {t}", "الإيجنت بيبعت تقرير كل {t}"],
  ["last live report {d}", "آخر تقرير مباشر {d}"], ["no provider", "من غير مزوّد"], ["{n} cores", "{n} كور"], ["{s} free of {t}", "فاضي {s} من {t}"],
  ["swap {s} of {t}", "swap {s} من {t}"], ["{s} used of {t} on {p}", "مستخدم {s} من {t} على {p}"], ["{n} of {m} on {p}", "{n} من {m} على {p}"],
  ["read {r}", "قراءة {r}"], ["write {r}", "كتابة {r}"], ["in {r}", "داخل {r}"], ["out {r}", "خارج {r}"], ["errors {n}", "أخطاء {n}"], ["drops {n}", "ضايع {n}"],
  ["1 min {n}", "دقيقة {n}"], ["5 min {n}", "5 دقايق {n}"], ["15 min {n}", "15 دقيقة {n}"], ["since the last boot", "من آخر تشغيل"],
  ["every reported container of the platform's compose project", "كل الـ containers اللي المنصة بلّغت بيها"], ["most: {x}", "الأكتر: {x}"], ["{n} since created", "{n} من وقت إنشائها"],
  ["images {s}", "الـ images {s}"], ["volumes {s}", "الـ volumes {s}"], ["build cache {s}", "كاش البناء {s}"],
  ["checked after each deploy's verify window (rule with 3d)", "بتتراجع بعد كل نشر"], ["a fixed SELECT 1", "استعلام ثابت: SELECT 1"],
  ["idle in transaction {n}", "واقفة جوه عملية {n}"], ["idle {n}", "ساكنة {n}"], ["active {n}", "نشطة {n}"],
  ["running longer than 30 s (backup sessions left out)", "شغّالة أكتر من 30 ثانية (من غير جلسات النسخ الاحتياطي)"], ["reads served from memory", "قراءات من الميموري"],
  ["backup sessions left out", "من غير جلسات النسخ الاحتياطي"], ["{n} requests in the last hour", "{n} طلب في آخر ساعة"], ["signed-in users now", "المستخدمين الداخلين دلوقتي"],
  ["{n} of {m} requests", "{n} من {m} طلب"], ["timed out {n}", "وقفت {n}"], ["cancelled by the user {n}", "لغاها المستخدم {n}"], ["shown, never alerted", "للعرض بس، من غير تنبيه"],
  ["the level counts the days they have been pending", "المستوى بيتحسب بعدد أيام الانتظار"], ["the level counts the days it has been required", "المستوى بيتحسب بعدد الأيام من وقت ما بقى مطلوب"],
  ["expected: {x}", "المتوقع: {x}"], ["counts only", "أعداد بس"], ["{n} dump entries", "{n} عنصر في النسخة"], ["last good {d}", "آخر نسخة سليمة {d}"], ["recorded {d}", "اتسجّل {d}"],
  ["differs from the panel's record (rule with 3d)", "مختلف عن المتسجّل في اللوحة"], ["version {n}", "نسخة {n}"], ["no expiry", "من غير تاريخ انتهاء"], ["{n} features enabled", "{n} ميزة شغّالة"],
  ["memory {s}", "الميموري {s}"], ["the server's clock against the panel's, from the last live report", "ساعة السيرفر قصاد ساعة اللوحة، من آخر تقرير مباشر"],
  ["until {d}", "لحد {d}"], ["alerts muted", "التنبيهات مكتومة"], ["{n} of {m}", "{n} من {m}"], ["{x}: {s} of {t}", "{x}: {s} من {t}"],
];

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const RULES = PHRASES.map(([en, ar]) => ({
  ar,
  keys: [...en.matchAll(/\{(\w)\}/g)].map((match) => match[1]!),
  shape: new RegExp(`^${en.split(/\{\w\}/).map(escape).join("(.+?)")}$`),
}));

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** one, two, three to ten, and the rest: "دقيقة", "دقيقتين", "5 دقايق", "20 دقيقة". */
const UNITS: Record<string, [one: string, two: string, few: string]> = {
  s: ["ثانية", "ثانيتين", "ثواني"], min: ["دقيقة", "دقيقتين", "دقايق"], h: ["ساعة", "ساعتين", "ساعات"], days: ["يوم", "يومين", "أيام"],
};

function counted(number: string, unit: string): string {
  const [one, two, few] = UNITS[unit]!;
  if (number === "1") return one;
  if (number === "2") return two;
  return `${number} ${/^\d+$/.test(number) && Number(number) >= 3 && Number(number) <= 10 ? few : one}`;
}

/** What fills a phrase: a duration and a date are written in Arabic, anything else keeps its own direction. */
function filling(text: string): string {
  const time = /^([\d.,]+) (s|min|h|days)$/.exec(text);
  if (time) return counted(time[1]!, time[2]!);
  const day = /^(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})(?:, (\d{2}:\d{2}) Cairo time)?$/.exec(text);
  if (day && MONTHS.includes(day[2]!)) {
    const iso = `${day[3]}-${String(MONTHS.indexOf(day[2]!) + 1).padStart(2, "0")}-${day[1]!.padStart(2, "0")}`;
    return `${formatDayIn(iso, "ar")}${day[4] ? `، ${day[4]} بتوقيت القاهرة` : ""}`;
  }
  return `\u2068${text}\u2069`;
}

function phrase(text: string): string {
  for (const { ar, keys, shape } of RULES) {
    const match = shape.exec(text);
    if (match) return ar.replace(/\{(\w)\}/g, (_, key: string) => filling(match[keys.indexOf(key) + 1]!)).replace(/\u2068(\d+)\u2069 يوم/g, (_, days: string) => counted(days, "days"));
  }
  return filling(text);
}

/** A value or a detail line of the server's, in the reader's language: its parts stand between " · ". */
export function statusText(text: string, language: Language): string {
  return language === "ar" ? text.split(" · ").map(phrase).join(" · ") : text;
}

/** The name of a value or of a limit's rule. */
export function statusName(name: string, language: Language): string {
  return language === "ar" && Object.hasOwn(STATUS_NAMES_AR, name) ? STATUS_NAMES_AR[name]! : name;
}

const UNIT_NAMES_AR: Record<string, string> = { count: "عدد", days: "يوم", s: "ثانية", ratio: "نسبة", flag: "أيوه أو لأ" };

/** The unit of a limit's rule beside its field: "%" and "ms" are the same in both languages. */
export function statusUnit(unit: string, language: Language): string {
  return language === "ar" && Object.hasOwn(UNIT_NAMES_AR, unit) ? UNIT_NAMES_AR[unit]! : unit;
}
