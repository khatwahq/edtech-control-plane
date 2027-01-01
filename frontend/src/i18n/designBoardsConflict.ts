/** Arabic of the page that settles two monthly reports of one version (features/finance/ConflictPage.tsx) and its refusals. */
export const CONFLICT_AR: Record<string, string> = {
  "Resolve conflict": "حل التعارض", "Needs a decision": "محتاج قرار", "Resolved": "اتحل",
  "Kept report": "التقرير المحفوظ", "Candidate {n}": "التقرير المختلف {n}", "Counts now": "هو المحسوب دلوقتي", "Superseded by a newer version": "فيه نسخة أحدث منه",
  "Not used": "مش مستخدم", "Waiting for a decision": "مستني قرار", "Field · section": "البيان", "Differs": "مختلف",
  "Received (Cairo)": "وصل (توقيت القاهرة)", "Signed by key": "مفتاح التوقيع", "Content fingerprint": "بصمة المحتوى", "{amount} ({n} paid)": "{amount} (عدد المدفوعات {n})",
  "Side by side": "مقارنة التقارير", "Scroll sideways to see every report and its button.": "حرّك الجدول بالعرض عشان تشوف كل تقرير والزرار بتاعه.", "Reports side by side": "التقارير جنب بعض", "1 difference": "اختلاف واحد", "{n} differences": "الاختلافات: {n}",
  "{client} · {month} · version {n}": "{client} · {month} · النسخة {n}", "Loading the conflict…": "بنحمّل التعارض…",
  "Two different reports claim this version: a broken agent or a forged report.": "فيه تقريرين مختلفين لنفس النسخة: يا إما برنامج السيرفر فيه مشكلة، يا إما تقرير مزوّر.",
  "{n} different reports claim this version: a broken agent or a forged report.": "فيه كذا تقرير مختلف لنفس النسخة (عددهم {n}): يا إما برنامج السيرفر فيه مشكلة، يا إما تقرير مزوّر.",
  "The kept report counts until a finance manager chooses. Nothing closes this conflict by itself.": "التقرير المحفوظ هو المحسوب لحد ما مسؤول المالية يختار. التعارض مش بيتقفل لوحده.",
  "Nothing closes this conflict by itself: a finance manager does.": "التعارض مش بيتقفل لوحده: لازم مسؤول المالية يقفله.", "The conflict is closed. Version {n} still counts for this month.": "التعارض هيتقفل. النسخة {n} هي اللي لسه محسوبة للشهر ده.", "Conflict resolved.": "التعارض اتحل.",
  "A finance manager has chosen the report that counts.": "مسؤول المالية اختار التقرير المحسوب.", "A candidate was chosen: it now counts for this version.": "التقرير المختلف هو اللي اتاختار، وبقى هو المحسوب للنسخة دي.",
  "This month is already invoiced. A choice here never changes the invoice.": "الشهر ده طلعت له فاتورة. الاختيار هنا مش بيغيّر الفاتورة.",
  "Version {newer} of this month has already settled the numbers. Another report of version {n} can no longer be used: keep the first report to close the conflict.": "النسخة {newer} من الشهر ده حسمت الأرقام خلاص. ماينفعش نستخدم تقرير تاني من النسخة {n}: سيب التقرير الأول عشان التعارض يتقفل.",
  "The totals are a client's sales: they are shown only with the business metrics permission as well.": "الإجماليات دي مبيعات العميل، فبتظهر بس للي معاه صلاحية أرقام البيزنس كمان.",
  "This conflict does not exist": "التعارض ده مش موجود", "Could not load this conflict": "معرفناش نحمّل التعارض ده",

  // the choice
  "Use this version": "استخدم النسخة دي", "Use this version?": "تستخدم النسخة دي؟", "What choosing this report changes": "اختيار التقرير ده هيغيّر إيه", "What happens · section": "إيه اللي هيحصل", "Resolving…": "بنحل التعارض…",
  "The kept report stays the one that counts for this month.": "التقرير المحفوظ هيفضل هو المحسوب للشهر ده.",
  "This report ({sha}) becomes the one that counts for this version. The kept report is marked as not used and stays stored.": "التقرير ده ({sha}) هيبقى هو المحسوب للنسخة دي. التقرير المحفوظ هيتعلّم إنه مش مستخدم، بس مش هيتمسح.",
  "The other reports are marked as not used and stay stored.": "باقي التقارير هتتعلّم إنها مش مستخدمة، بس مش هتتمسح.",
  "Every alert of this conflict is closed. Your choice is recorded in the audit log.": "كل تنبيهات التعارض ده هتتقفل. اختيارك بيتسجّل في سجل النشاط.",
  "This month is already invoiced. The invoice is not changed: decide on a credit note or an adjustment separately.": "الشهر ده طلعت له فاتورة. الفاتورة مش هتتغيّر: إشعار الخصم أو التسوية قرار لوحده.",
  "You will be asked for your authenticator code to confirm.": "هيتطلب منك كود تطبيق المصادقة عشان تأكّد.",
  "Conflict resolved: the kept report still counts.": "التعارض اتحل: التقرير المحفوظ لسه هو المحسوب.", "Conflict resolved: the chosen report now counts.": "التعارض اتحل: التقرير اللي اخترته بقى هو المحسوب.",

  // why a choice was refused (features/finance/codes.ts CONFLICT_REFUSAL_TEXT)
  "You need both finance permissions, finance.view and finance.manage, to resolve a conflict.": "محتاج صلاحيتين المالية (العرض والإدارة) عشان تحل التعارض.",
  "This report does not exist any more. Go back to the alerts.": "التقرير ده ما بقاش موجود. ارجع للتنبيهات.",
  "Someone else resolved this conflict, or another conflicting report came in, while you were deciding. Nothing was changed. The page shows it as it is now: look again before you choose.": "حد تاني حل التعارض، أو وصل تقرير مختلف كمان، وإنت بتقرّر. مفيش حاجة اتغيّرت. الصفحة بتعرض الوضع الحالي: راجعه تاني قبل ما تختار.",
  "This conflict is already resolved. Nothing was changed.": "التعارض ده محلول خلاص. مفيش حاجة اتغيّرت.",
  "That report is not one of this conflict's open choices any more. Reload the page.": "التقرير ده ما بقاش من الاختيارات المتاحة. حمّل الصفحة تاني.",
  "A newer version of this month's report has already settled the numbers, so another report of this version cannot be used. Keep the first report: that closes the conflict.": "فيه نسخة أحدث من تقرير الشهر ده حسمت الأرقام خلاص، فماينفعش نستخدم تقرير تاني من النسخة دي. سيب التقرير الأول: كده التعارض هيتقفل.",
  "The key that signed this report has been revoked since, so it cannot be used.": "المفتاح اللي وقّع التقرير ده اتلغى بعدها، فماينفعش يتستخدم.",
};
