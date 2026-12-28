/** Arabic for a client's quick details, archiving several clients at once and the "no business source" warning. The English text is the key. */
export const CLIENT_SHEET_AR: Record<string, string> = {
  "Restore {count}": "رجّع {count}", "Archive {count}": "أرشف {count}", "Restore 1 client?": "ترجّع العميل ده؟", "Archive 1 client?": "تأرشف العميل ده؟", "Restore {count} clients?": "ترجّع العملاء دول ({count})؟", "Archive {count} clients?": "تأرشف العملاء دول ({count})؟",
  "Restore client": "رجّع العميل", "Archive client": "أرشف العميل", "Restore clients": "رجّع العملاء", "Archive clients": "أرشف العملاء",
  "{count} clients restored.": "العملاء رجعوا ({count}).", "{count} clients archived.": "العملاء اتأرشفوا ({count}).", "Not restored:": "مرجعوش:", "Not archived:": "متأرشفوش:",
  "Each client comes back as active, with its servers and contacts as they were.": "كل عميل بيرجع نشط، بسيرفراته وجهات اتصاله زي ما كانوا.",
  "Archived clients are kept for history and hidden from the default list. Nothing is deleted, and each can be restored.": "العملاء المؤرشفين بيفضلوا محفوظين للتاريخ وبيختفوا من القايمة العادية. مفيش حاجة بتتمسح، وتقدر ترجّع أي واحد.",
  "Each one is sent on its own, on the version shown in the list. A client someone changed meanwhile is left unchanged.": "كل عميل بيتبعت لوحده، زي ما هو ظاهر في القايمة. لو حد عدّل عميل في الوقت ده، هيفضل زي ما هو.",
  "Someone else changed it meanwhile, so it was left as it is. Look at it, then try again.": "حد تاني عدّله في الوقت ده، فاتساب زي ما هو. بص عليه وجرّب تاني.",
  "No business source.": "مفيش سيرفر بنحسب منه الأرقام.",
  "This client has more than one server in service (ready or in maintenance) and none is chosen to count its business numbers, so no new numbers are counted. Staff who manage servers can choose one on that server's sheet.": "العميل ده عنده أكتر من سيرفر في الخدمة (جاهز أو في صيانة) ومفيش واحد متحدد نحسب منه أرقام البيزنس، فمفيش أرقام جديدة بتتحسب. اللي بيدير السيرفرات يقدر يحدد واحد من تفاصيل السيرفر.",
  "Could not load this client": "مقدرناش نحمّل العميل ده", "Business numbers": "أرقام البيزنس", "Sales history": "تاريخ المبيعات", "Features file": "ملف المزايا", "Record the contract": "سجّل العقد", "Support WhatsApp group link": "لينك جروب الدعم على واتساب",
  "Restore {name}?": "ترجّع {name}؟", "Client restored.": "العميل رجع.", "The client comes back as active, with its servers and contacts as they were.": "العميل بيرجع نشط، بسيرفراته وجهات اتصاله زي ما كانوا.",
  "Archive {name}?": "تأرشف {name}؟", "Client archived.": "العميل اتأرشف.", "An archived client is kept for history and hidden from the default list. Nothing is deleted, and it can be restored.": "العميل المؤرشف بيفضل محفوظ للتاريخ وبيختفي من القايمة العادية. مفيش حاجة بتتمسح، وتقدر ترجّعه.",
  "Its servers stay assigned; no server can be newly assigned to it while it is archived.": "سيرفراته بتفضل مربوطة بيه، ومفيش سيرفر جديد يتربط بيه وهو مؤرشف.",
  "Enforced by the deploy engine: a client that may not receive updates gets no deployment.": "ده بيتطبّق وقت النشر: العميل اللي مالوش تحديثات مبيتنشرش عليه.",
  "This client is live: its servers cannot be unassigned, decommissioned or archived until the client is suspended or archived.": "العميل ده شغّال: سيرفراته مينفعش تتشال منه ولا تخرج من الخدمة ولا تتأرشف غير لما العميل يتوقف أو يتأرشف.",
  "Could not load this client's deployments": "معرفناش نحمّل تركيبات العميل ده",
};
