import { formatDayIn, formatMonthIn } from "@/lib/datetime";

import type { Language } from "./core";
import { STATUS_NAMES_AR } from "./statusRows";

/**
 * Arabic for the sentence the server writes in an alert. The API sends the sentence, not its parts, so each fixed one is
 * known here by its shape: "{s}" stands for what the server fills in (a name, a version, a code) and stays as it came;
 * "{n:days}" is a number with its noun, "{d:date}" a day, "{m:month}" a month, "{r:rule}" a limit's own name and "{k:copy}" a kind of backup, "{f:key}" a key's fingerprint, "{p:person}" a name or the words for a key that is nobody's of the list. "|" marks
 * where the server puts two phrases together (alertText.test.ts looks for every phrase in the backend's source). A
 * sentence that is not here, and everything a person typed, stays as it was sent.
 */
export const ALERT_TEXTS: [en: string, ar: string][] = [
  // a server and its site
  ["Server {s} is down: |the API health check| has failed {n:times} checks in a row since {t} UTC ({e}).", "سيرفر {s} واقع: فحص الـ API فشل {n:times} ورا بعض من {t} بتوقيت UTC ({e})."],
  ["Server {s} is down: |the website| has failed {n:times} checks in a row since {t} UTC ({e}).", "سيرفر {s} واقع: الموقع مردّش {n:times} ورا بعض من {t} بتوقيت UTC ({e})."],
  ["Server {s} is down: |the dashboard| has failed {n:times} checks in a row since {t} UTC ({e}).", "سيرفر {s} واقع: لوحة التحكم مردّتش {n:times} ورا بعض من {t} بتوقيت UTC ({e})."],
  ["Server {s} is down: the API health check has failed {n:times} checks in a row ({e}).", "سيرفر {s} واقع: فحص الـ API فشل {n:times} ورا بعض ({e})."],
  ["Server {s} is not probed from outside: |it has no client|. A down server would go unnoticed.", "سيرفر {s} مش بيتفحص من برّه لأنه مالوش عميل. لو وقع محدش هياخد باله."],
  ["Server {s} is not probed from outside: |its address is not an IP address|. A down server would go unnoticed.", "سيرفر {s} مش بيتفحص من برّه لأن عنوانه مش عنوان IP. لو وقع محدش هياخد باله."],
  ["Server {s} is not probed from outside: |its client has no domain|. A down server would go unnoticed.", "سيرفر {s} مش بيتفحص من برّه لأن عميله مالوش دومين. لو وقع محدش هياخد باله."],
  ["Server {s} is not probed from outside: |its address is not a public IP address|. A down server would go unnoticed.", "سيرفر {s} مش بيتفحص من برّه لأن عنوانه مش IP عام. لو وقع محدش هياخد باله."],
  ["The TLS certificate of server {s} |has expired| ({d:date}).", "شهادة TLS بتاعة سيرفر {s} انتهت ({d:date})."],
  ["The TLS certificate of server {s} |expires in {n:days} days| ({d:date}).", "شهادة TLS بتاعة سيرفر {s} بتنتهي بعد {n:days} ({d:date})."],
  ["The TLS certificate of server {s} does not cover: {x}.", "شهادة TLS بتاعة سيرفر {s} مش شاملة: {x}."],
  ["The provider renewal of server {s} |has passed: record the new date| ({d:date}).", "ميعاد تجديد سيرفر {s} عند المزوّد فات ({d:date}). سجّل الميعاد الجديد."],
  ["The provider renewal of server {s} |is today| ({d:date}).", "تجديد سيرفر {s} عند المزوّد النهارده ({d:date})."],
  ["The provider renewal of server {s} |is in {n:days} days| ({d:date}).", "تجديد سيرفر {s} عند المزوّد بعد {n:days} ({d:date})."],
  ["The provider renewal of server {s} is in {n:days} days.", "تجديد سيرفر {s} عند المزوّد بعد {n:days}."],
  ["Server {s} has been in maintenance {n:hours} hours in the last 7 days (alerts muted).", "سيرفر {s} كان في الصيانة {n:hours} في آخر 7 أيام (وتنبيهاته مكتومة)."],
  ["The {k:copy} backup of server {s} failed.", "النسخة الاحتياطية {k:copy} بتاعة سيرفر {s} فشلت."],
  ["Server {s} has no successful {k:copy} backup in the last {n:hours} hours.", "سيرفر {s}: النسخة الاحتياطية {k:copy} مفيش منها واحدة سليمة في آخر {n:hours}."],
  ["The restore drill of {c}'s sealed env backup is overdue or failed.", "تجربة استرجاع نسخة env المقفولة بتاعة {c} متأخرة أو فشلت."],
  ["Contabo lists no server with the panel's tag any more, so the provider list is now empty. If the servers still exist, put the tag back on them in Contabo.", "Contabo مبقتش مظهرة أي سيرفر عليه علامة اللوحة، فقايمة المزوّد بقت فاضية. لو السيرفرات لسه موجودة، رجّع العلامة عليها في Contabo."],
  ["Server {s} is prepared. The setup finished without a problem.", "سيرفر {s} جاهز. التجهيز خلص من غير مشاكل."],
  ["The panel's root key is still on a prepared server.", "مفتاح root بتاع اللوحة لسه على سيرفر اتجهّز."],
  // people's SSH keys on a server; only Owners get these
  ["{s} put the SSH key of {p} ({f:key}) on the server {x}. Did you expect it? Then mark this as seen. If not: remove the key on the server's page now, and change your panel password.",
    "{s} حط مفتاح SSH بتاع {p} ({f:key}) على سيرفر {x}. لو كنت متوقّع ده، علّم إنك شفته. لو لأ: شيل المفتاح من صفحة السيرفر دلوقتي، وغيّر كلمة السر بتاعتك في اللوحة."],
  ["The SSH key of {p:person} ({f:key}) was to come off the server {x}, and that is not done: this person may still be able to log in there. |Open the server's page, read its keys again and remove the key once more.",
    "مفتاح SSH بتاع {p:person} ({f:key}) كان المفروض يتشال من سيرفر {x}، وده لسه ما تمّش: ممكن الشخص ده لسه يقدر يدخل هناك. افتح صفحة السيرفر، اقرا مفاتيحه تاني، وشيل المفتاح مرة كمان."],
  ["The SSH key of {p:person} ({f:key}) was to come off the server {x}, and that is not done: this person may still be able to log in there. |The panel does not connect to an archived server. If the machine still runs, restore the server in the panel and remove the key again, or delete its line on the machine. If it is gone, mark this as seen.",
    "مفتاح SSH بتاع {p:person} ({f:key}) كان المفروض يتشال من سيرفر {x}، وده لسه ما تمّش: ممكن الشخص ده لسه يقدر يدخل هناك. اللوحة مش بتتصل بسيرفر متأرشف. لو الجهاز لسه شغّال، رجّع السيرفر من الأرشيف في اللوحة وشيل المفتاح تاني، أو امسح سطر المفتاح من الجهاز نفسه. لو الجهاز مبقاش موجود، علّم إنك شفته."],
  // the monitoring agent
  ["The agent of server {s} has sent no report for {n:minutes} minutes; the server still answers.", "الإيجنت بتاع سيرفر {s} مبعتش تقرير من {n:minutes}، والسيرفر لسه بيرد."],
  ["The agent of server {s} has not reported for {n:minutes} minutes.", "الإيجنت بتاع سيرفر {s} مبعتش تقرير من {n:minutes}."],
  ["The agent of server {s} started with a new state (its volume or container was recreated).", "الإيجنت بتاع سيرفر {s} بدأ من الأول (الـ volume أو الـ container بتاعه اتعمل من جديد)."],
  ["The agent's reports of server {s} are refused ({n} in a row): usually a version skew between the agent and the panel.", "تقارير الإيجنت بتاع سيرفر {s} بتترفض ({n} ورا بعض). غالبًا نسخة الإيجنت مختلفة عن نسخة اللوحة."],
  ["The agent's reports of server {s} are ignored ({n} in a row): they repeat a sequence number already received.", "تقارير الإيجنت بتاع سيرفر {s} بتتجاهل ({n} ورا بعض)، لأن رقمها وصل قبل كده."],
  ["A report for server {s} came from an address that is not the server's and was refused. If the server's address did not change, its report token may be stolen: revoke it.", "تقرير لسيرفر {s} جه من عنوان مش بتاعه واترفض. لو عنوان السيرفر متغيّرش، ممكن مفتاح تقاريره يكون اتسرق: الغيه."],
  ["The new report token of server {s} sent no report within 7 days and was revoked; the old token keeps working. Rotate again and check the delivery.", "مفتاح التقارير الجديد بتاع سيرفر {s} مبعتش أي تقرير في 7 أيام فاتلغى، والقديم لسه شغّال. غيّره تاني وراجع إنه وصل."],
  ["The new report token of server {s} has sent no report for 24 hours: the delivery may have failed (the old token keeps working).", "مفتاح التقارير الجديد بتاع سيرفر {s} مبعتش أي تقرير من 24 ساعة. ممكن يكون موصلش (القديم لسه شغّال)."],
  ["Server {s} reports {x} off, but its features file has {y}, which needs them. Turn them on again on the server.", "سيرفر {s} بيقول إن {x} مقفولة، وملف المزايا بتاعه فيه {y} ومحتاجها. شغّلها تاني على السيرفر."],
  // the limits
  ["{r:rule} on server {s} for at least {n:days} days.", "{r:rule} على سيرفر {s} من {n:days} على الأقل."],
  ["{r:rule} on server {s} is {v} (|critical|: |at least| {l}).", "{r:rule} على سيرفر {s}: {v} (الحد الحرج {l})."],
  ["{r:rule} on server {s} is {v} (|critical|: |at most| {l}).", "{r:rule} على سيرفر {s}: {v} (أقل من الحد الحرج {l})."],
  ["{r:rule} on server {s} is {v} (|warning|: |at least| {l}).", "{r:rule} على سيرفر {s}: {v} (حد التحذير {l})."],
  ["{r:rule} on server {s} is {v} (|warning|: |at most| {l}).", "{r:rule} على سيرفر {s}: {v} (أقل من حد التحذير {l})."],
  ["{r:rule} on server {s} is {v}.", "{r:rule} على سيرفر {s}: {v}."],
  ["{r:rule} on server {s}.", "{r:rule} على سيرفر {s}."],
  // deployments and features files
  ["Deployment finished: server {s} runs {v}.", "النشر خلص: سيرفر {s} شغّال على {v}."],
  ["Deployment of {v} to server {s} finished, but the server did not report {w} within 10 minutes (it reports |nothing|).", "نشر {v} على سيرفر {s} خلص، بس السيرفر مأكدش {w} في 10 دقايق (مبلّغش بحاجة)."],
  ["Deployment of {v} to server {s} finished, but the server did not report {w} within 10 minutes (it reports {x}).", "نشر {v} على سيرفر {s} خلص، بس السيرفر مأكدش {w} في 10 دقايق (بيقول {x})."],
  ["Deployment of {v} to server {s} is still unknown 15 minutes after its run ended: nothing confirms what runs there. Reconcile it, or check the server (BREAK_GLASS.md §3).", "نشر {v} على سيرفر {s} لسه نتيجته مش معروفة بعد 15 دقيقة من نهايته: مفيش حاجة بتأكد إيه اللي شغّال هناك. طابقه، أو راجع السيرفر (BREAK_GLASS.md §3)."],
  ["Deployment of {v} to server {s}: no result 30 minutes after it started (the worker stopped?). Its state is unknown.", "نشر {v} على سيرفر {s}: مفيش نتيجة بعد 30 دقيقة من بدايته (ممكن الـ worker وقف). حالته مش معروفة."],
  ["Deployment of {v} to server {s}: {x} ({y}).", "نشر {v} على سيرفر {s}: {x} ({y})."],
  ["An Owner confirmed a deployment of {v} to the live server {s} without a second person ({x}).", "مالك أكّد نشر {v} على السيرفر اللايف {s} من غير شخص تاني ({x})."],
  ["Features file version {v} could not be sent to server {s}: {x}.", "ملف المزايا نسخة {v} متبعتش لسيرفر {s}: {x}."],
  ["Features file version {v}: the installer on |server {s}| refused it ({x}).", "ملف المزايا نسخة {v}: برنامج التركيب على سيرفر {s} رفضه ({x})."],
  ["Features file version {v} not delivered to |server {s}| ({x}).", "ملف المزايا نسخة {v} موصلش لسيرفر {s} ({x})."],
  ["Features file of {c} ({g}) expired on {d:date} (Cairo): the platform switches its modules off. The renewal is not confirmed.", "ملف المزايا بتاع {c} ({g}) انتهى يوم {d:date} بتوقيت القاهرة: المنصة بتقفل المزايا. التجديد متأكدش."],
  // the client and its name
  ["The domain of client {c} is connected and points to its server.", "دومين العميل {c} اتوصّل وبيشاور على سيرفره."],
  // the client's money
  ["Invoice {i} of {c} is overdue.", "الفاتورة {i} بتاعة {c} متأخرة."],
  ["Consider suspending {c}: invoice {i} is {n:days} days overdue.", "فكّر في إيقاف {c}: الفاتورة {i} متأخرة {n:days}."],
  ["No monthly report from client {c} for {m:month} yet (it was due on the {x}rd). Check its server's agent.", "العميل {c} لسه مبعتش تقرير {m:month} (كان ميعاده يوم {x} في الشهر). راجع الإيجنت على سيرفره."],
  ["{c} has a service charge no invoice can carry: it waits for a contract.", "{c} عليه رسوم خدمة مفيش فاتورة تشيلها: مستنية عقد."],
  ["The numbers of {c} for {m:month} changed after its invoice was issued. Compare them, then settle or dismiss the difference.", "أرقام {c} في {m:month} اتغيّرت بعد ما فاتورته صدرت. قارنهم، وبعدها سوّي الفرق أو تجاهله."],
  ["Two different sales totals of client {c} for {m:month} carry the same time: the first one stays. A broken sender or a forged report; check server {s}.", "إجماليين مبيعات مختلفين للعميل {c} في {m:month} بنفس الوقت، والأول هو اللي فضل. يا إما الإرسال بايظ يا إما التقرير مزوّر: راجع سيرفر {s}."],
  ["Sales events of client {c} are missing from sequence {n}: nothing after it is kept. Check server {s}.", "مبيعات العميل {c} ناقصة من رقم {n}، ومفيش حاجة بعده بتتسجّل. راجع سيرفر {s}."],
  ["Server {s} sends sales events of client {c} but is not its business source: nothing from it is kept. If it is the client's server now, choose it as the business source.", "سيرفر {s} بيبعت مبيعات العميل {c} وهو مش مصدر أرقامه، فمفيش حاجة منه بتتسجّل. لو بقى هو سيرفر العميل، اختاره مصدر للأرقام."],
  ["{x} was due on {d:date} and no expense is recorded for it yet.", "{x} كان مستحق يوم {d:date}، ولسه مفيش مصروف متسجّل ليه."],
  ["{x} is due on {d:date}.", "{x} مستحق يوم {d:date}."],
  // learning reports
  ["Server {s} sends learning reports of client {c} but is not its business source: nothing from it is kept. If it is the client's server now, choose it as the business source.", "سيرفر {s} بيبعت تقارير تعليم العميل {c} وهو مش مصدر أرقامه، فمفيش حاجة منه بتتسجّل. لو بقى هو سيرفر العميل، اختاره مصدر للأرقام."],
  // the video service
  ["The video library of client {c} needs a look at the video service: a request about it ended without a sure result ({x}).", "مكتبة فيديو العميل {c} محتاجة مراجعة عند خدمة الفيديو: طلب عليها خلص من غير نتيجة أكيدة ({x})."],
  ["The video library of client {c} did not take every protection and player setting ({x}). Its lectures may be less protected than they must be. Apply the settings again.", "مكتبة فيديو العميل {c} ما أخدتش كل إعدادات الحماية والمشغّل ({x}). ممكن محاضراته تكون محمية أقل من اللازم. طبّق الإعدادات تاني."],
  // Khatwa AI
  ["Azure takes no recordings now: students' recordings wait.", "Azure مش بياخد تسجيلات دلوقتي: تسجيلات الطلاب مستنية."],
  ["Azure refuses the free key, so its free minutes are not used.", "Azure رافض المفتاح المجاني، فدقايقه المجانية مش بتتستخدم."],
  ["Azure answered \"too many requests\" several times in the last 24 hours.", "Azure رد كذا مرة في آخر 24 ساعة إن الطلبات كتير."],
  ["More than {n}% of Azure's free minutes of this month are used.", "اتستخدم أكتر من {n}% من دقايق Azure المجانية الشهر ده."],
  ["The panel cannot tell how much {x} credit is left. Reconcile its balance.", "اللوحة مش عارفة باقي كام من رصيد {x}. طابق رصيده."],
  ["{x} has no credit left by our count. Top it up, or reconcile its balance.", "بحسابنا رصيد {x} خلص. اشحنه، أو طابق رصيده."],
  ["{x} credit fell below {n:days} days at the spend of the week before. Top it up.", "رصيد {x} بقى يكفي أقل من {n:days} بمعدل صرف الأسبوع اللي فات. اشحنه."],
  ["{x} has passed its monthly budget for {m:month}. The service goes on.", "{x} عدّى ميزانيته الشهرية في {m:month}. الخدمة مكمّلة."],
  ["{x} has used more than {n}% of its monthly budget for {m:month}.", "{x} استخدم أكتر من {n}% من ميزانيته الشهرية في {m:month}."],
  // the panel itself
  ["Panel update to {x} did not finish: {y} ({z}).", "تحديث اللوحة لـ {x} مخلصش: {y} ({z})."],
  ["An Owner asked to update the panel to {x} without a second Owner ({y}). It can be cancelled until the server takes it.", "مالك طلب تحديث اللوحة لـ {x} من غير مالك تاني ({y}). ينفع يتلغي لحد ما السيرفر ياخده."],
  ["The report endpoint refused {n} requests without a valid token within an hour: someone may be guessing tokens.", "عنوان التقارير رفض {n} طلب من غير مفتاح صالح في ساعة: ممكن حد يكون بيخمّن المفاتيح."],
  ["{x} messages are failing ({y}). Alerts still show in the panel; check the channel's settings and the network.", "رسائل {x} مش بتوصل ({y}). التنبيهات لسه بتظهر في اللوحة. راجع إعدادات القناة والشبكة."],
];

/** The noun of a number: one, two (a word of its own, no number), and three to ten. */
const NOUNS: Record<string, [one: string, two: string, few: string]> = {
  days: ["يوم", "يومين", "أيام"], hours: ["ساعة", "ساعتين", "ساعات"], minutes: ["دقيقة", "دقيقتين", "دقايق"], times: ["مرة", "مرتين", "مرات"],
};
const COPIES: Record<string, string> = { nightly: "اليومية", offsite: "الخارجية", predeploy: "اللي قبل النشر" };
const RULE = new Intl.PluralRules("ar");

/** What fills a place, or null when it is not of its kind: then the sentence is another one. */
function filled(value: string, kind: string | undefined): string | null {
  if (kind === "person" && value === "somebody who is not on the list") return "حد مش في القايمة";
  if (kind === undefined || kind === "key" || kind === "person") return `\u2068${value}\u2069`;
  if (kind === "rule") return Object.hasOwn(STATUS_NAMES_AR, value) ? STATUS_NAMES_AR[value]! : null;
  if (kind === "copy") {
    const copies = value.split(", ");
    return copies.every((copy) => Object.hasOwn(COPIES, copy)) ? copies.map((copy) => COPIES[copy]).join("، ") : null;
  }
  if (kind === "date") return /^\d{4}-\d{2}-\d{2}$/.test(value) ? formatDayIn(value, "ar") : null;
  if (kind === "month") return /^\d{4}-\d{2}$/.test(value) ? formatMonthIn(value, "ar") : null;
  if (!/^\d+(\.\d+)?$/.test(value)) return null;
  const count = Number(value);
  const noun = NOUNS[kind]!;
  const rule = RULE.select(count);
  return rule === "two" ? noun[1] : count === 1 ? noun[0] : `${value} ${noun[rule === "few" ? 2 : 0]}`;
}

const PLACE = /\{(\w+)(?::(\w+))?\}/g;
const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** A fingerprint is looked for by its own shape: a name before it may hold brackets. */
const SPOT: Record<string, string> = { key: "(SHA256:[A-Za-z0-9+/=]+)" };
const SHAPES = ALERT_TEXTS.map(([en, ar]) => {
  const plain = en.replaceAll("|", "");
  return { ar, places: [...plain.matchAll(PLACE)].map(([, name, kind]) => ({ name: name!, kind })), shape: new RegExp(`^${plain.split(/(\{\w+(?::\w+)?\})/).map((part, index) => (index % 2 ? SPOT[part.slice(1, -1).split(":")[1] ?? ""] ?? "(.+?)" : escape(part))).join("")}$`) };
});

/** The server's sentence in the reader's language, or null when Arabic has none: show the sentence as it came. */
export function alertTextAr(text: string): string | null {
  for (const { ar, places, shape } of SHAPES) {
    const match = shape.exec(text);
    if (!match) continue;
    const values = new Map(places.map(({ name, kind }, index) => [name, filled(match[index + 1]!, kind)]));
    if ([...values.values()].includes(null)) continue;
    return ar.replace(PLACE, (_, name: string) => values.get(name)!);
  }
  return null;
}

export function alertText(text: string, language: Language): string {
  return (language === "ar" ? alertTextAr(text) : null) ?? text;
}
