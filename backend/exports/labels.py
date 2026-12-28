"""The words of a file for a person (``language``): each column's heading, each code's words, and the dataset's own
name, in English and Egyptian Arabic. Without a language a file keeps the API's column names and codes, for a program.

A file for a person leaves out the panel's own ids: they say nothing to a reader."""

from __future__ import annotations

LANGUAGES = ("en", "ar")
IDS = frozenset(
    ("id", "client_id", "client_slug", "related_id", "vendor_id", "category_id", "expense_id", "reverses_id",
     "reversed_by_id")
)  # fmt: skip

DATASETS = {
    "finance": ("Finance", "المالية"),
    "clients": ("Clients", "العملاء"),
    "expenses": ("Expenses", "المصروفات"),
    "expense_allocations": ("Expense allocations", "توزيع المصروفات"),
    "vendors": ("Vendors", "المورّدين"),
    "contracts": ("Contracts", "العقود"),
    "invoices": ("Invoices", "الفواتير"),
    "payments": ("Payments", "المدفوعات"),
    "revenue_share": ("Revenue share", "نسبة الإيراد"),
    "profit_and_loss": ("Profit and loss", "الأرباح والخسائر"),
    "activity": ("Client activity", "نشاط العملاء"),
}

COLUMNS = {
    "record_type": ("Type", "النوع"),
    "client_name": ("Client", "العميل"),
    "number": ("Number", "الرقم"),
    "status": ("Status", "الحالة"),
    "method": ("Method", "طريقة الدفع"),
    "purpose": ("For", "مقابل"),
    "service": ("Service", "الخدمة"),
    "period": ("Month", "الشهر"),
    "date": ("Date", "التاريخ"),
    "due_on": ("Due on", "تستحق يوم"),
    "currency": ("Currency", "العملة"),
    "amount": ("Amount", "المبلغ"),
    "net_invoiced": ("Net invoiced", "صافي الفواتير"),
    "net_cash": ("Net received", "صافي المستلم"),
    "amount_hidden": ("Amount hidden", "المبلغ مخفي"),
    "settlement": ("Payment status", "حالة الدفع"),
    "paid_amount": ("Paid", "المدفوع"),
    "open_amount": ("Still owed", "الباقي"),
    "fx_rate": ("Exchange rate", "سعر الصرف"),
    "fx_currency": ("Rate to", "السعر مقابل"),
    "amount_egp": ("Amount in EGP", "المبلغ بالجنيه"),
    "kind": ("Kind", "النوع"),
    "stage": ("Stage", "المرحلة"),
    "domain": ("Domain", "الدومين"),
    "support_policy": ("Support policy", "سياسة الدعم"),
    "support_until": ("Support until", "الدعم لحد"),
    "contract_start": ("Contract start", "بداية العقد"),
    "contract_end": ("Contract end", "نهاية العقد"),
    "contact_name": ("Contact", "جهة الاتصال"),
    "contact_role": ("Role", "الدور"),
    "contact_email_masked": ("Email (masked)", "الإيميل (مخفي)"),
    "contact_phone_masked": ("Phone (masked)", "التليفون (مخفي)"),
    "spent_on": ("Spent on", "تاريخ الصرف"),
    "vendor_name": ("Vendor", "المورّد"),
    "category_name": ("Category", "الفئة"),
    "net_amount": ("Net amount", "الصافي"),
    "paid_from": ("Paid from", "اتدفع من"),
    "cycle": ("Repeats", "بيتكرر"),
    "allocation_count": ("Allocations", "عدد التوزيعات"),
    "recorded_at": ("Recorded at", "اتسجّل في"),
    "expense_number": ("Expense", "المصروف"),
    "expense_kind": ("Kind", "النوع"),
    "allocated_amount": ("Allocated", "المبلغ الموزّع"),
    "net_allocated_amount": ("Net allocated", "صافي الموزّع"),
    "name": ("Name", "الاسم"),
    "active": ("In use", "مستخدم"),
    "plan": ("Plan", "الخطة"),
    "value_kind": ("Value is", "نوع القيمة"),
    "starts_on": ("Starts on", "بيبدأ يوم"),
    "signed_on": ("Signed on", "اتوقّع يوم"),
    "ends_on": ("Ends on", "بينتهي يوم"),
    "sales_paid": ("Client's sales", "مبيعات العميل"),
    "sales_reversed": ("Sales reversed", "مبيعات اتلغت"),
    "reconciliation": ("Sales check", "مطابقة المبيعات"),
    "rate_percent": ("Our rate %", "نسبتنا %"),
    "share_amount": ("Our share", "نصيبنا"),
    "share_source": ("Share from", "مصدر النصيب"),
    "incomplete": ("Not complete", "مش كامل"),
    "invoice_number": ("Invoice", "الفاتورة"),
    "complete": ("Month closed", "الشهر مقفول"),
    "revenue": ("Revenue", "الإيرادات"),
    "expenses": ("Expenses", "المصروفات"),
    "profit": ("Profit", "الربح"),
    "margin_percent": ("Margin %", "الهامش %"),
    "profit_lms": ("Profit: LMS", "ربح LMS"),
    "profit_khatwa_ai": ("Profit: Khatwa AI", "ربح Khatwa AI"),
    "profit_vstream": ("Profit: VStream", "ربح VStream"),
    "untagged_revenue": ("Revenue without a service", "إيراد من غير خدمة"),
    "shared_expenses": ("Shared costs", "مصروفات مشتركة"),
    "rates_missing": ("Exchange rate missing", "سعر صرف ناقص"),
    "day": ("Day", "اليوم"),
    "client_kind": ("Client kind", "نوع العميل"),
    "students_total": ("Students", "الطلاب"),
    "active_1d": ("Active that day", "نشطين في اليوم"),
    "active_7d": ("Active in 7 days", "نشطين في 7 أيام"),
    "active_30d": ("Active in 30 days", "نشطين في 30 يوم"),
    "paying_students": ("Paying students", "طلاب دفعوا"),
    "courses_published": ("Courses published", "الكورسات المنشورة"),
    "enrollments_total": ("All enrolments", "كل الاشتراكات"),
    "enrollments": ("New enrolments", "اشتراكات جديدة"),
    "registrations": ("New students", "طلاب جداد"),
    "watch_hours": ("Watch hours", "ساعات المشاهدة"),
    "lectures_watched": ("Lectures watched", "محاضرات اتشافت"),
    "lecture_completions": ("Lectures completed", "محاضرات خلصت"),
    "exam_attempts": ("Exam attempts", "محاولات الامتحانات"),
    "exam_submissions": ("Exams handed in", "امتحانات اتسلّمت"),
    "interactive_answers": ("Interactive answers", "إجابات تفاعلية"),
    "daily_actions": ("Daily actions", "حركات اليوم"),
    "speaking_students": ("Speaking students that day", "طلاب Speaking في اليوم"),
    "speaking_students_month": ("Speaking students this month", "طلاب Speaking في الشهر"),
    "speaking_students_30d": ("Speaking students in 30 days", "طلاب Speaking في 30 يوم"),
    "speaking_students_total": ("All Speaking students", "كل طلاب Speaking"),
    "speaking_attempts": ("Speaking attempts", "محاولات Speaking"),
    "speaking_minutes": ("Speaking minutes", "دقايق Speaking"),
    "speaking_score_avg": ("Average Speaking score", "متوسط درجة Speaking"),
    "speaking_refused_no_minutes": ("Speaking refused: no minutes", "Speaking مرفوض: مفيش دقايق"),
    "speaking_refused_service": ("Speaking refused: service", "Speaking مرفوض: الخدمة"),
    "orders": ("Paid orders", "الأوردرات المدفوعة"),
}

YES_NO = {True: ("yes", "أيوه"), False: ("no", "لأ")}

# the codes in the columns of ``CODED``; one that is not here is written as it is
CODED = frozenset(
    ("record_type", "status", "method", "purpose", "service", "settlement", "kind", "client_kind", "expense_kind",
     "stage", "support_policy", "cycle", "value_kind", "reconciliation", "share_source")
)  # fmt: skip
WORDS = {
    "invoice": ("Invoice", "فاتورة"),
    "credit_note": ("Credit note", "إشعار خصم"),
    "payment": ("Payment", "دفعة"),
    "refund": ("Refund", "استرداد"),
    "reversal": ("Reversal", "إلغاء قيد"),
    "expense": ("Expense", "مصروف"),
    "draft": ("Draft", "مسودة"),
    "issued": ("Issued", "صادرة"),
    "overdue": ("Overdue", "متأخرة"),
    "void": ("Void", "ملغية"),
    "active": ("Active", "شغّال"),
    "awaiting_first_payment": ("Awaiting first payment", "مستني أول دفعة"),
    "ended": ("Ended", "انتهى"),
    "suspended": ("Suspended", "موقوف"),
    "archived": ("Archived", "متأرشف"),
    "bank_transfer": ("Bank transfer", "تحويل بنكي"),
    "instapay": ("InstaPay", "إنستاباي"),
    "wallet": ("Wallet", "محفظة"),
    "cash": ("Cash", "كاش"),
    "other": ("Other", "حاجة تانية"),
    "upfront": ("Upfront", "مقدّم"),
    "revenue_share": ("Revenue share", "نسبة الإيراد"),
    "base_fee": ("Monthly fee", "رسوم شهرية"),
    "lms": ("LMS", "LMS"),
    "khatwa_ai": ("Khatwa AI", "Khatwa AI"),
    "vstream": ("VStream", "VStream"),
    "unpaid": ("Unpaid", "مش مدفوعة"),
    "partly_paid": ("Partly paid", "مدفوع جزء منها"),
    "paid": ("Paid", "مدفوعة"),
    "credited": ("Credited", "متغطية بإشعار خصم"),
    "monthly": ("Every month", "كل شهر"),
    "yearly": ("Every year", "كل سنة"),
    "customer": ("Customer", "عميل"),
    "internal": ("Internal", "داخلي"),
    "uat": ("UAT", "تجريبي"),
    "live": ("Live", "شغّال للطلاب"),
    "matched": ("Matched", "مطابقة"),
    "mismatch": ("Does not match", "مش مطابقة"),
    "pending": ("Not checked yet", "لسه متراجعتش"),
    "no_report": ("No report", "مفيش تقرير"),
    "billed": ("Issued invoice", "فاتورة صادرة"),
    "estimated": ("Estimate", "تقديري"),
}


def for_a_person(columns: tuple[str, ...], rows: list[dict], language: str) -> tuple[list[str], list[str], list[dict]]:
    """``(headings, columns, rows)`` in ``language``."""
    at = LANGUAGES.index(language)
    kept = [name for name in columns if name not in IDS]

    def word(name: str, value):
        if isinstance(value, bool):
            return YES_NO[value][at]
        if name in CODED and value in WORDS:
            return WORDS[value][at]
        return value

    return [COLUMNS[name][at] for name in kept], kept, [{n: word(n, row.get(n)) for n in kept} for row in rows]
