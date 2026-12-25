import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";

import { amountDigits } from "./format";

/**
 * The words of the Khatwa AI screens: the boards' own English is the key and their Arabic the value (Screens 63 to 65).
 * Its own list, not BOARD_AR: these boards say some words differently from the Finance ones (Revenue, Margin, Remove).
 */
export const AI_AR: Record<string, string> = {
  "Clients": "العملاء", "Money": "الفلوس", "Providers": "المزودين",
  // clients
  "Active clients": "عملاء شغّالين", "all on Azure + Claude": "كلهم على Azure + Claude",
  "Minutes used": "الدقايق المستخدمة", "of {n} in pools this month": "من {n} في الأرصدة الشهر ده",
  "Pending requests": "طلبات مستنية", "need your approval": "محتاجة موافقتك", "nothing waiting": "مفيش حاجة مستنية",
  "Healthy · all": "سليمين", "Needs attention": "محتاج متابعة", "Unknown": "مش معروف",
  "Pending minute requests": "طلبات الدقايق المستنية", "Client": "العميل", "Pack": "الباقة", "Requested": "اتطلب", "Pool now": "الرصيد دلوقتي",
  "min": "دقيقة", "pool {p} used": "الرصيد مستخدم منه {p}", "Decline": "ارفض", "Approve": "وافق",
  "Approving adds the minutes to the pool right away and puts the pack price on the client's next invoice. Nobody is charged automatically.": "الموافقة بتزوّد الدقايق في الرصيد فورًا وبتضيف سعر الباقة على فاتورة العميل الجاية. محدش بيتحاسب تلقائيًا.",
  "No requests are waiting.": "مفيش طلبات مستنية.",
  "Request approved. The minutes are in the pool and the price is on the next invoice.": "الطلب اتوافق عليه. الدقايق بقت في الرصيد والسعر على الفاتورة الجاية.", "The minutes are in the pool. The pack has no price, so nothing went on the invoice.": "الدقايق بقت في الرصيد. الباقة ملهاش سعر، فمفيش حاجة اتضافت على الفاتورة.",
  "The minutes are in the pool. We could not tell whether the price is on an invoice, so check before you bill it.": "الدقايق بقت في الرصيد. مقدرناش نعرف السعر على فاتورة ولا لأ، فراجع قبل ما تحاسب عليه.",
  "The minutes are in the pool, but the price did not reach the invoice. Use “Add to the invoice” in this list.": "الدقايق بقت في الرصيد، بس السعر موصلش للفاتورة. استخدم «ضيفه على الفاتورة» في القايمة دي.",
  "no price": "من غير سعر", "price hidden for your role": "السعر مخفي عن دورك", "Price": "السعر",
  "Approve the extra minutes?": "توافق على الدقايق الزيادة؟", "Add the price to the invoice?": "تضيف السعر على الفاتورة؟",
  "The minutes go into the pool right away, and this price goes on the client's next invoice. Without a contract in force, it waits for one.": "الدقايق هتدخل الرصيد فورًا، والسعر ده هيتضاف على فاتورة العميل الجاية. لو مفيش عقد ساري، هيستنى لحد ما يبقى فيه.",
  "The minutes go into the pool right away.": "الدقايق هتدخل الرصيد فورًا.",
  "The client already has the minutes. If you billed them by hand, do not add the price: they would pay twice.": "العميل واخد الدقايق فعلًا. لو حاسبته عليها بإيدك، متضيفش السعر: هيدفع مرتين.",
  "We could not tell whether the price is on an invoice, so check before you bill it.": "مقدرناش نعرف السعر على فاتورة ولا لأ، فراجع قبل ما تحاسب عليه.",
  "Approved, waiting for a contract": "اتوافق عليه، ومستني عقد", "The price will be invoiced once the client has a contract.": "السعر هيتحاسب لما العميل يبقى ليه عقد.",
  "The minutes are in the pool. The price will be invoiced once the client has a contract.": "الدقايق بقت في الرصيد. السعر هيتحاسب لما العميل يبقى ليه عقد.",
  "Finance cancelled this charge, so it is not invoiced again.": "المالية لغت المبلغ ده، فمش هيتحاسب تاني.",
  "Approved, not on the invoice": "اتوافق عليه، ومش على الفاتورة", "Add to the invoice": "ضيفه على الفاتورة",
  "The price is on the client's next invoice.": "السعر بقى على فاتورة العميل الجاية.", "The price did not reach the invoice. Try again.": "السعر موصلش للفاتورة. جرّب تاني.",
  "Request declined.": "الطلب اترفض.",
  "Clients: subscription, pool and usage": "العملاء: الاشتراك والرصيد والاستخدام", "Add client": "ضيف عميل",
  "Subscription": "الاشتراك", "Pool (min)": "الرصيد (دقيقة)", "Used this month": "المستخدم الشهر ده", "Renews": "التجديد", "Status": "الحالة",
  "Teacher": "مدرس", "No plan yet": "مفيش اشتراك لسه", "Custom": "مخصص", "/ mo": "/ شهر", "day {n}": "يوم {n}",
  "Already approved, price not invoiced yet": "اتوافق عليها، والسعر لسه ما نزلش في فاتورة",
  "Request pending": "طلب مستني", "Healthy": "سليم", "Running low": "الرصيد قرب يخلص", "Pool used up": "الرصيد خلص", "Suspended": "موقوف",
  "No client uses the AI Speaking Reviewer yet.": "مفيش عميل بيستخدم AI Speaking Reviewer لسه.",
  // add a client
  "Set a client up on the AI Speaking Reviewer.": "جهّز عميل على AI Speaking Reviewer.", "Choose a client": "اختار عميل",
  "Minutes every month": "الدقايق كل شهر", "Renewal day": "يوم التجديد", "From 1 to 28.": "من 1 لـ 28.",
  "Every client is already set up.": "كل العملاء متجهزين.", "You need permission to see clients for this.": "محتاج صلاحية عرض العملاء عشان تعمل ده.",
  "Client added.": "العميل اتضاف.", "Cancel": "إلغاء",
  "Teacher: $400 for 20,000 min": "مدرس: 400 دولار لـ 20,000 دقيقة", "Price every month": "السعر كل شهر",
  "The client was set up, but the subscription was not saved. Add it from here again.": "العميل اتجهز، بس الاشتراك متحفظش. ضيفه من هنا تاني.",
  // packs
  "Extra-minute packs": "باقات الدقايق الزيادة", "Add pack": "ضيف باقة",
  "Each client has its own packs and prices. These are the packs the client sees in Request more minutes.": "كل عميل ليه باقاته وأسعاره. دي الباقات اللي العميل بيشوفها في طلب دقايق زيادة.",
  "Minutes": "الدقايق", "Price (USD)": "السعر (دولار)", "Price in USD": "السعر بالدولار", "Edit": "عدّل", "Remove": "احذف", "Save pack": "احفظ الباقة",
  "Removing a pack asks you to confirm first. A request already sent keeps the pack and price the client saw.": "حذف الباقة بيطلب تأكيد الأول. الطلب اللي اتبعت قبل كده بيفضل بالباقة والسعر اللي العميل شافهم.",
  "This client has no packs yet.": "العميل ده ملوش باقات لسه.", "Pack saved.": "الباقة اتحفظت.", "Pack removed.": "الباقة اتحذفت.",
  "Remove this pack?": "تحذف الباقة دي؟", "{client} stops seeing the {n} min pack. The record of it stays.": "{client} مش هيشوف باقة الـ {n} دقيقة تاني. سجلها بيفضل موجود.",
  "Keep it": "سيبها", "Remove pack": "احذف الباقة",
  "Write whole minutes, above zero.": "اكتب دقايق صحيحة، أكبر من صفر.", "Write a price, like 30 or 30.50.": "اكتب سعر، زي 30 أو 30.50.",
  // money
  "Revenue": "الإيراد", "Cost": "التكلفة", "Azure + Claude + DeepSeek + server": "Azure + Claude + DeepSeek + server",
  "Gross profit": "إجمالي الربح", "after provider and server cost": "بعد تكلفة المزودين والسيرفر", "Margin": "الهامش",
  "Cost vs revenue, per client": "التكلفة قصاد الإيراد، لكل عميل", "Server": "السيرفر", "Total": "الإجمالي",
  "Amounts are in USD. The Azure cost is our estimate, not its invoice. The server cost is split by minutes used. No exchange rate is applied.": "المبالغ بالدولار. تكلفة Azure تقديري، مش فاتورتها. تكلفة السيرفر بتتقسم حسب الدقايق المستخدمة. مفيش سعر صرف متحسب.",
  "Cost per assessment": "تكلفة التقييم الواحد", "per assessment": "للتقييم",
  "{cost} of cost over {n} assessments ({m} min at about {s} s each).": "تكلفة {cost} على {n} تقييم ({m} دقيقة، حوالي {s} ثواني للتقييم).",
  "The AI service does not report costs yet, so cost, profit and margin are not known.": "خدمة الـ AI لسه مبتبعتش التكاليف، فالتكلفة والربح والهامش مش معروفين.",
  "A client that used minutes has no subscription recorded, so total profit and margin are not known.": "فيه عميل استخدم دقايق ومش متسجّل له اشتراك، فإجمالي الربح والهامش مش معروفين.",
  "The server's monthly cost is not recorded for every day of this period, so cost, profit and margin are not known.": "تكلفة السيرفر الشهرية مش متسجّلة لكل أيام الفترة دي، فالتكلفة والربح والهامش مش معروفين.",
  "Some older attempts have a total cost only, not split between Azure and LLM.": "فيه محاولات قديمة ليها تكلفة إجمالية بس، مش متقسّمة بين Azure والـ LLM.",
  "The totals include usage that is not linked to a client here.": "الإجمالي فيه استخدام مش مربوط بعميل هنا.",
  "An approved pack has no date, so its price may be missing.": "فيه باقة اتوافق عليها من غير تاريخ، فسعرها ممكن يكون ناقص.",
  "Some amounts of this period are not complete.": "فيه مبالغ في الفترة دي مش كاملة.",
  "Not linked to a client": "مش مربوط بعميل",
  "No assessments in this period.": "مفيش تقييمات في الفترة دي.",
  "GPU readiness": "جاهزية الـ GPU", "of about {n} min break-even": "من حوالي {n} دقيقة نقطة التعادل",
  "min in this period; break-even is about {n} min a month": "دقيقة في الفترة دي؛ نقطة التعادل حوالي {n} دقيقة في الشهر",
  "Below break-even": "تحت نقطة التعادل", "At or above break-even": "وصل نقطة التعادل",
  "Info only. Below break-even, Azure + Claude costs less than running our own GPU. Nothing changes automatically; the move is decided on total minutes across all clients.": "معلومة بس. تحت نقطة التعادل، Azure + Claude أرخص من GPU بتاعنا. مفيش حاجة بتتغيّر تلقائيًا؛ النقل بيتقرر على إجمالي الدقايق لكل العملاء.",
  "Hidden for your role": "مخفي عن دورك", "Amounts need the AI costs permission.": "المبالغ محتاجة صلاحية تكاليف الـ AI.",
  // providers
  "Owners only": "للأونرز بس", "Primary": "الأساسي", "Fallback": "احتياطي", "Not in use": "مش مستخدم",
  "Connected": "متوصّل", "Not connected": "مش متوصّل", "Not set up": "مش متظبط",
  "Used for": "بيُستخدم في", "Region": "المنطقة", "Service": "الخدمة", "Model": "الموديل", "API key": "مفتاح الـ API",
  "Pronunciation scores": "درجات النطق", "Arabic feedback text": "نص التقييم بالعربي",
  "Set on the AI server": "متظبط على سيرفر الـ AI", "Not set on the AI server": "مش متظبط على سيرفر الـ AI",
  "The owner sets keys on the AI server. The panel never shows or stores them.": "الأونر بيظبط المفاتيح على سيرفر الـ AI. البانل مبيعرضهاش ومبيخزنهاش.",
  "Test connection": "اختبر الاتصال", "The connection works.": "الاتصال شغّال.", "The connection failed.": "الاتصال فشل.",
  "Monthly budget alert": "تنبيه ميزانية الشهر", "Save": "احفظ", "Budget saved.": "الميزانية اتحفظت.",
  "Write an amount, like 300, or leave it empty for no alert.": "اكتب مبلغ، زي 300، أو سيبه فاضي لو مش عايز تنبيه.",
  "This month:": "الشهر ده:", "Over budget": "عدّى الميزانية", "some attempts have no split by provider": "فيه محاولات مش متقسّمة على المزودين",
  "the AI service does not report it yet": "خدمة الـ AI لسه مبتبعتهاش", "it could not be read now": "مقدرناش نقراها دلوقتي",
  "Set the provider's key on the AI server first.": "ظبّط مفتاح المزوّد على سيرفر الـ AI الأول.", "This page is out of date. Reload it and try again.": "الصفحة دي قديمة. حمّلها تاني وجرّب.",
  "Khatwa AI server": "سيرفر Khatwa AI", "Hosting": "الاستضافة", "Own separate VPS": "VPS مستقل", "Recordings": "التسجيلات", "Stored on this server": "متخزنة على السيرفر ده",
  "Budget alerts": "تنبيهات الميزانية",
  "The panel warns you in the Inbox when this month cost at a provider passes its budget. It does not stop the service.": "البانل بيبلّغك في الوارد لما تكلفة الشهر عند مزوّد تعدّي ميزانيته. مبيوقّفش الخدمة.",
  "The service can add another provider later, for example our own GPU engine, without changing the LMS.": "الخدمة تقدر تضيف مزوّد تاني بعدين، زي محرك GPU بتاعنا، من غير ما نغيّر في الـ LMS.",
  // states
  "Loading…": "بيحمّل…", "Try again": "جرّب تاني", "We could not load this.": "مقدرناش نحمّل ده.",
  "The panel is not connected to the AI service.": "البانل مش متوصّل بخدمة الـ AI.",
  "Its address and admin key are set on the panel's server. Nothing here works until then.": "عنوان الخدمة ومفتاح الإدارة بيتظبطوا على سيرفر البانل. مفيش حاجة هنا هتشتغل قبل كده.",
  "Not allowed for your role": "مش مسموح لدورك", "Close": "اقفل",
  // prosody
  "Pronunciation + rhythm and intonation (Prosody)": "النطق + الإيقاع والنغمة (Prosody)",
  "Off: pronunciation only": "مقفول: النطق بس", "On: rhythm and intonation too": "شغّال: ومعاه الإيقاع والنغمة",
  "Not on this AI server yet": "مش موجود على سيرفر الـ AI ده لسه",
  "With prosody, the overall score includes rhythm and intonation, so scores from before and after are not comparable. It applies to new attempts only.": "مع Prosody الدرجة الكلية بتشمل الإيقاع والنغمة، فالدرجات قبل وبعد ما تتقارنش ببعض. وبيمشي على المحاولات الجديدة بس.",
  "It adds {n} to our cost for each hour of audio.": "بيزوّد تكلفتنا {n} على كل ساعة صوت.",
  "Azure scores it only for: {list}.": "Azure بيقيّمه للهجات دي بس: {list}.",
  "Prosody is on for {name}.": "اتفعّل Prosody لـ {name}.", "Prosody is off for {name}.": "اتقفل Prosody لـ {name}.",
  // refusals
  "The AI server does not have prosody yet, so nothing was changed. Update it first.": "سيرفر الـ AI لسه مفيهوش Prosody، فمفيش حاجة اتغيّرت. حدّثه الأول.",
  "The client's month has just renewed. Look at the pool and try again.": "شهر العميل لسه متجدد حالًا. بص على الرصيد وجرّب تاني.",
  "This pack is no longer in the client's list. Reload the page.": "الباقة دي مبقتش في قايمة العميل. حمّل الصفحة تاني.",
  "A subscription cannot start on a future day yet.": "الاشتراك مينفعش يبدأ في يوم جاي لسه.",
  "The minutes may have changed, but the subscription was not saved. Save it again.": "الدقايق ممكن تكون اتغيّرت، بس الاشتراك متحفظش. احفظه تاني.",
  "This was tested a moment ago. Wait a minute and try again.": "ده اتجرّب من شوية. استنى دقيقة وجرّب تاني.",
  "Something went wrong. Try again.": "حصلت مشكلة. جرّب تاني.", "Could not reach the server.": "مقدرناش نوصل للسيرفر.",
  "You don't have permission to do this.": "معندكش صلاحية تعمل ده.", "This no longer exists. Reload the page.": "ده مبقاش موجود. حمّل الصفحة تاني.",
  "Confirmation with your authenticator is required. Try again and enter a code.": "لازم تأكيد من تطبيق المصادقة. جرّب تاني واكتب الكود.",
  "Someone else changed this meanwhile. It has been reloaded: review it and save again.": "حد تاني غيّر ده في الأثناء. اتحمّل من جديد: راجعه واحفظ تاني.",
  "Someone else already decided this request.": "حد تاني قرر في الطلب ده قبلك.", "This client is already set up.": "العميل ده متجهز قبل كده.",
  "This request has a price without a currency, so it was not approved. Correct the pack in the AI service first.": "الطلب ده سعره من غير عملة، فالموافقة عليه ما تمّتش. صلّح الباقة في خدمة الـ AI الأول.",
  "This client is archived.": "العميل ده متأرشف.", "The AI service could not be reached.": "مقدرناش نوصل لخدمة الـ AI.",
  "The AI service refused these values.": "خدمة الـ AI رفضت القيم دي.",
  "The answer was lost, so the change may or may not have been made. Check before repeating.": "الرد ضاع، فممكن التغيير يكون اتعمل أو لأ. اتأكد قبل ما تكرر.",
};

export type Tx = (en: string, values?: Record<string, string | number>) => string;

export function useAiText() {
  const { language, dir } = useT();
  const tx: Tx = (en, values = {}) =>
    Object.entries(values).reduce((text, [key, value]) => text.replace(`{${key}}`, String(value)), (language === "ar" ? AI_AR[en] ?? en : en).replace(/ · all$/, ""));
  return { tx, language, dir };
}

/** The plain text of an amount, for a sentence: "$257" / "257 دولار". */
export function useAmountText() {
  const { language } = useAiText();
  return (micro: number, currency: string, places?: number) => {
    const digits = amountDigits(micro, places);
    if (language === "ar") return `${digits} ${currency === "USD" ? "دولار" : currency}`;
    return currency === "USD" ? (digits.startsWith("−") ? `−$${digits.slice(1)}` : `$${digits}`) : `${currency} ${digits}`;
  };
}

const REFUSALS: Record<string, string> = {
  permission_denied: "You don't have permission to do this.",
  not_found: "This no longer exists. Reload the page.",
  remote_not_found: "This no longer exists. Reload the page.",
  tenant_not_linked: "This no longer exists. Reload the page.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
  stale_version: "Someone else changed this meanwhile. It has been reloaded: review it and save again.",
  already_decided: "Someone else already decided this request.",
  price_unclear: "This request has a price without a currency, so it was not approved. Correct the pack in the AI service first.",
  already_linked: "This client is already set up.",
  client_archived: "This client is archived.",
  ai_reviewer_off: "The panel is not connected to the AI service.",
  ai_reviewer_network: "The AI service could not be reached.",
  ai_reviewer_unauthorized: "The AI service could not be reached.",
  ai_reviewer_bad_response: "The AI service could not be reached.",
  remote_rejected: "The AI service refused these values.",
  outcome_unknown: "The answer was lost, so the change may or may not have been made. Check before repeating.",
  cycle_moved: "The client's month has just renewed. Look at the pool and try again.",
  unknown_pack: "This pack is no longer in the client's list. Reload the page.",
  plan_starts_later: "A subscription cannot start on a future day yet.",
  plan_not_recorded: "The minutes may have changed, but the subscription was not saved. Save it again.",
  prosody_not_supported: "The AI server does not have prosody yet, so nothing was changed. Update it first.",
  provider_not_configured: "Set the provider's key on the AI server first.",
  version_required: "This page is out of date. Reload it and try again.",
  throttled: "This was tested a moment ago. Wait a minute and try again.",
  fetch_error: "Could not reach the server.",
};

/** A refused request in the screen's words (the caller passes it through `tx`). */
export function refusal(error: unknown): string {
  return REFUSALS[(error as Partial<ApiError> | undefined)?.code ?? ""] ?? "Something went wrong. Try again.";
}
