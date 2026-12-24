/** Arabic of the invoice dialogs that issue or rebuild a draft (features/finance/Invoices.tsx). The key is the English on the screen. */
export const INVOICES_AR: Record<string, string> = {
  "Rebuild": "ابني من جديد",
  "Rebuild draft": "ابني المسودة من جديد",
  "Rebuild the {month} draft?": "نبني مسودة {month} من جديد؟",
  "Something this draft is built from has changed: a report, an order that was reversed, a charge, an adjustment or the contract. It cannot be issued as it is.":
    "في حاجة المسودة دي مبنية عليها اتغيّرت: تقرير، أو أوردر اترجع، أو مبلغ خدمة، أو تسوية، أو العقد. فمينفعش تتصدر زي ما هي.",
  "Rebuilding works its lines out again from today's data and keeps its adjustments. Look at the new lines, then issue it.":
    "البناء من جديد بيحسب البنود من بيانات النهارده وبيسيب التسويات زي ما هي. راجع البنود الجديدة، وبعدها أصدر الفاتورة.",
  "Draft rebuilt. Look at it again before you issue it.": "المسودة اتبنت من جديد. راجعها قبل ما تصدرها.",
  "This draft is out of date: something it is built from has changed. Rebuild it, look at it again, then issue it.":
    "المسودة دي قديمة: في حاجة مبنية عليها اتغيّرت. ابنيها من جديد وراجعها، وبعدها أصدرها.",
  "It asks for a code from your authenticator.": "هيطلب كود من تطبيق المصادقة.",
  "Issue": "أصدر",
  "Issue invoice": "أصدر الفاتورة",
  "Issue the {month} invoice?": "نصدر فاتورة {month}؟",
  "Invoice issued.": "الفاتورة اتصدرت.",
  "It gets the next invoice number and its due date, and its content is frozen as issued: it never changes after this.":
    "هتاخد رقم الفاتورة اللي عليه الدور وميعاد الاستحقاق، ومحتواها هيثبت زي ما اتصدر: مش هيتغيّر بعد كده.",
  "A mistake later is voided, or reduced with a credit note.": "لو طلع فيها غلط بعدين، بتتلغي أو بتقل بإشعار دائن.",
  "Revenue share missing": "نسبة الإيراد ناقصة",
  "The revenue share per order is not on this draft: the platform's signed sales totals of the month have not come.":
    "نسبة الإيراد على كل أوردر مش في المسودة دي: إجمالي مبيعات الشهر الموقّع لسه ما وصلش من المنصة.",
  "The revenue share per order is not on this draft: the sales events do not match the platform's signed totals.":
    "نسبة الإيراد على كل أوردر مش في المسودة دي: أحداث البيع مش مطابقة للإجمالي الموقّع من المنصة.",
  "Issue it anyway. I understand this month's revenue share will not be billed on this invoice.":
    "أصدرها برضه. أنا فاهم إن نسبة إيراد الشهر ده مش هتتحسب في الفاتورة دي.",
  "Confirm it, or wait until the revenue share can be counted.": "أكّد ده، أو استنى لحد ما نسبة الإيراد تتحسب.",
  "The commission per order is missing: the platform's signed sales totals of the month have not come. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد على كل أوردر ناقصة: إجمالي مبيعات الشهر الموقّع لسه ما وصلش. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "The commission per order is missing: the sales events do not match the platform's signed totals. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد على كل أوردر ناقصة: أحداث البيع مش مطابقة للإجمالي الموقّع. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "{n} of the {all} orders billed here were reversed later. Credited on later invoices: {given}. Still to credit: {open}.":
    "{n} من {all} أوردر اتحسبوا هنا اترجعوا بعد كده. اتخصم في فواتير بعدها: {given}. لسه هيتخصم: {open}.",
};
