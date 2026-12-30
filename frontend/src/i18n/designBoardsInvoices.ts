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
  "This invoice will go out without the revenue share, or without part of it, because:": "الفاتورة دي هتطلع من غير نسبة الإيراد أو من غير جزء منها، عشان:",
  "The month's report has not come from the platform yet.": "تقرير الشهر لسه ما وصلش من المنصة.",
  "The month has no student count.": "الشهر ده مالوش عدد طلاب.",
  "The finance settings do not say which student count to use.": "إعدادات المالية مش محدد فيها نحسب بأنهي عدد طلاب.",
  "The client's band is negotiated and has no rate in the contract.": "شريحة العميل بالاتفاق، ومالهاش نسبة في العقد.",
  "The contract has no revenue share rate or amount yet.": "العقد لسه مفيهوش نسبة أو مبلغ لنسبة الإيراد.",
  "The contract still has the old tiered terms.": "العقد لسه بشروط الشرايح القديمة.",
  "Part of the month is in another currency than the contract.": "جزء من الشهر بعملة غير عملة العقد.",
  "The platform's signed sales totals of the month have not come.": "إجمالي مبيعات الشهر الموقّع لسه ما وصلش من المنصة.",
  "The sales events do not match the platform's signed totals.": "أحداث البيع مش مطابقة للإجمالي الموقّع من المنصة.",
  "You can put this right first, then rebuild the draft:": "تقدر تصلّح ده الأول، وبعدها تبني المسودة من جديد:",
  "Open finance settings": "افتح إعدادات المالية",
  "Open the contract": "افتح العقد",
  "Issue it anyway. I understand that what is missing will not be billed on this invoice.":
    "أصدرها برضه. أنا فاهم إن الناقص ده مش هيتحسب في الفاتورة دي.",
  "Confirm it, or wait until the revenue share can be counted.": "أكّد ده، أو استنى لحد ما نسبة الإيراد تتحسب.",
  "The commission per order is missing: the platform's signed sales totals of the month have not come. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد على كل أوردر ناقصة: إجمالي مبيعات الشهر الموقّع لسه ما وصلش. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "The commission per order is missing: the sales events do not match the platform's signed totals. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد على كل أوردر ناقصة: أحداث البيع مش مطابقة للإجمالي الموقّع. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "{n} of the {all} orders billed here were reversed later. Credited on later invoices: {given}.":
    "{n} من {all} أوردر اتحسبوا هنا اترجعوا بعد كده. اتخصم في فواتير بعدها: {given}.",
  "Credited by credit notes: {notes}.": "واتخصم بإشعارات دائن: {notes}.",
  "{open} more comes off the client's next invoice by itself.": "لسه {open} هيتخصموا لوحدهم من فاتورة العميل الجاية.",
  "Orders of this invoice were reversed, and {open} comes off the client's next invoice by itself.":
    "في أوردرات من الفاتورة دي اترجعت، ولسه {open} هيتخصموا لوحدهم من فاتورة العميل الجاية.",
  "This credit note is for": "إشعار الدائن ده بتاع",
  "Choose": "اختار",
  "The reversed orders: it is taken off that automatic credit": "الأوردرات اللي اترجعت: يتشال من الخصم التلقائي ده",
  "Something else: that automatic credit stays": "حاجة تانية: الخصم التلقائي يفضل زي ما هو",
  "Choose what this credit note is for.": "اختار إشعار الدائن ده بتاع إيه.",
  "For the reversed orders, give at most {open}.": "للأوردرات اللي اترجعت، أقصى مبلغ {open}.",
  "This invoice has an open credit for reversed orders. Say whether this credit note is for them.": "الفاتورة دي ليها خصم مفتوح لأوردرات اترجعت. حدد إشعار الدائن ده بتاعها ولا لأ.",
  "This invoice has no open credit for reversed orders.": "الفاتورة دي مالهاش خصم مفتوح لأوردرات اترجعت.",
  "This is more than the open credit for reversed orders. Write another credit note for the rest.": "ده أكبر من الخصم المفتوح للأوردرات اللي اترجعت. اعمل إشعار دائن تاني بالباقي.",
  "Revenue share is missing: the month's report has not come. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: تقرير الشهر لسه ما وصلش. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "Revenue share is missing: the month has no student count. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: الشهر مالوش عدد طلاب. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "Revenue share is missing: the finance settings do not say which student count picks the band. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: إعدادات المالية مش محدد فيها عدد الطلاب اللي بيحدد الشريحة. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "Revenue share is missing: the client's band has no rate in the contract. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: شريحة العميل مالهاش نسبة في العقد. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "Revenue share is missing: the contract's terms have no rate or amount yet. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: شروط العقد لسه مفيهاش نسبة أو مبلغ. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "Revenue share is missing: the contract still has the retired tiered model. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: العقد لسه على الشرايح القديمة. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "Revenue share is missing: part of the month is in another currency than the contract. Issuing without it needs a confirmation of that reason.":
    "نسبة الإيراد ناقصة: جزء من الشهر بعملة غير عملة العقد. لازم تأكّد السبب ده عشان تصدر من غيرها.",
  "A later invoice already gave back reversed orders of this one, so it is not voided. Void that later invoice first, or write a credit note for the part that was not given back yet.":
    "في فاتورة بعدها رجّعت أوردرات من دي، فمش هتتلغي. الغي الفاتورة اللي بعدها الأول، أو اعمل إشعار دائن بالجزء اللي لسه ما رجعش.",
  "Credit note": "إشعار دائن",
  "Credit note on invoice {number}": "إشعار دائن على الفاتورة {number}",
  "Issue credit note": "أصدر إشعار الدائن",
  "A credit note reduces an issued invoice. It gets its own number, and the credit notes never add up to more than the invoice's total ({total}).": "إشعار الدائن بيقلل فاتورة اتصدرت. بياخد رقم لوحده، ومجموع إشعارات الدائن ما بيعديش إجمالي الفاتورة ({total}).",
  "Give an amount above zero.": "اكتب مبلغ أكبر من صفر.",
  "Give the reason.": "اكتب السبب.",
  "Credit note issued.": "إشعار الدائن اتصدر.",
  "Reason": "السبب",
  "The client will see this reason.": "العميل هيشوف السبب ده.",
  "Write an amount in digits, with a dot before any decimals.": "اكتب المبلغ بالأرقام، وبنقطة قبل الكسور.",
  "This amount is too large.": "المبلغ ده كبير زيادة عن اللازم.",
};
