"""The Arabic of the panel's staff mail (owner, 23 Dec): plain Egyptian wording, Latin digits as in the panel.

Alert texts are built in English where the condition is seen and are shown in the panel as they are; their mail says in
Arabic what happened and what to do, by the alert's kind, and nothing in English (the details are the panel's). Staff
notices carry their own Arabic beside their English at the call site (``Ar``).
"""

from __future__ import annotations

import re
from typing import NamedTuple

from django.conf import settings


class Ar(NamedTuple):
    subject: str
    body: str


_ARABIC = re.compile("[\u0600-\u06ff]")
EXPIRES = {"30 minutes": "30 دقيقة"}


def prefix(lang: str) -> str:
    """The tag that starts a staff mail's subject."""
    return "[لوحة خطوة]" if lang == "ar" else "[Control Plane]"


def is_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text))


def ltr(value) -> str:
    """A date, time or code inside Arabic text: the marks keep its parts in their written order."""
    return f"\u200e{value}\u200e"


def language(user) -> str:
    """The person's own display language; unset means the panel's mail default (Arabic)."""
    return user.language or settings.MAIL_DEFAULT_LANGUAGE


SEVERITY = {"info": "معلومة", "warning": "تحذير", "critical": "حرج"}
EVENT = {"opened": "", "escalated": "بقى ", "resolved": "اتحل: "}
ALERT_KIND_LABEL = "تنبيه"
NOTICE_LABEL = "إشعار للفريق"
OPEN_IN_PANEL = "افتح في اللوحة"
TODO = "المطلوب"
RESOLVED = "الحالة اللي كانت سبب التنبيه انتهت."
NOTHING_TO_DO = "مفيش حاجة مطلوبة منك."

# kind -> (what happened, what to do)
ALERTS: dict[str, tuple[str, str]] = {}


def _add(what: str, do: str, *kinds: str) -> None:
    for kind in kinds:
        ALERTS[kind] = (what, do)


_MONITOR = "افتح صفحة السيرفر وشوف حالة المراقبة."
# servers
_add("السيرفر مش بيرد", "افتح صفحة السيرفر وشوف حالة المراقبة، واتأكد إنه شغال عند مزود الخدمة.", "health.down")
_add("وكيل المراقبة على السيرفر بطّل يبعت", "اتأكد إن السيرفر شغال وإن الوكيل شغال عليه.", "agent.silent")
_add("تقرير من وكيل المراقبة اترفض", _MONITOR, "agent.refused")
_add("وكيل المراقبة بيبعت بيانات اللوحة مش بتقبلها", _MONITOR, "agent.ignored")
_add("وكيل المراقبة اتعمل له إعادة ضبط", NOTHING_TO_DO, "agent.reset")
_add("ساعة السيرفر مش مظبوطة", "ظبط مزامنة الوقت على السيرفر.", "clock.skew")
_add(
    "تقرير جه من عنوان غير عنوان السيرفر واترفض",
    "لو عنوان السيرفر ما اتغيرش، يبقى التوكن ممكن يكون اتسرق: الغيه.",
    "report.source",
)
_add("توكن التقارير محتاج يتغير", "اعمل توكن جديد من صفحة السيرفر.", "token.rotation")
_add(
    "طلبات كتير من غير توكن صحيح على نقطة استقبال التقارير", "راجع الطلبات؛ ممكن حد بيخمن التوكنات.", "ingest.guessing"
)
_add("السيرفر ملوش عنوان اللوحة تقدر تفحصه", "سجل دومين أو عنوان السيرفر في اللوحة.", "probe.no_target")
_add("شهادة الأمان (TLS) قربت تنتهي", "جدد الشهادة قبل ما الموقع يقف.", "tls.expiry")
_add("شهادة الأمان (TLS) مش بتغطي كل أسماء الموقع", "راجع الدومينات وأعد إصدار الشهادة.", "tls.names")
_add("ميعاد تجديد السيرفر عند المزود قرّب", "جدد السيرفر من حساب المزود.", "renewal.due")
_add("الصيانة طولت عن المسموح", "اقفل وضع الصيانة أو راجع سببه.", "maintenance.excess")
_add(
    "المزود مبقاش مرجّع أي سيرفر بوسم اللوحة",
    "لو السيرفرات لسه موجودة، رجّع الوسم عليها من حساب المزود.",
    "provider.snapshot_empty",
)
_add("المعالج (CPU) عالي على السيرفر", _MONITOR, "rule.cpu", "rule.load")
_add("الذاكرة (RAM) قربت تخلص على السيرفر", _MONITOR, "rule.memory", "rule.container_memory")
_add("مساحة القرص قربت تخلص", "فضّي مساحة أو كبّر القرص قبل ما السيرفر يقف.", "rule.disk", "rule.inodes")
_add("القرص مشغول جدًا", _MONITOR, "rule.disk_busy")
_add("في حاويات (containers) واقفة أو بتعيد التشغيل", _MONITOR, "rule.containers_down", "rule.container_restarts")
_add("قاعدة البيانات مش بترد", "افتح صفحة السيرفر فورًا وراجع قاعدة البيانات.", "rule.db_down")
_add(
    "قاعدة البيانات بطيئة أو مضغوطة",
    _MONITOR,
    "rule.db_ms",
    "rule.db_connections",
    "rule.db_long_queries",
    "rule.db_cache_hit",
    "rule.db_deadlocks",
    "rule.db_locks",
    "rule.db_oldest_tx",
)
_add(
    "النسخ الاحتياطي محتاج مراجعة",
    "راجع إعدادات النسخ الاحتياطي على السيرفر.",
    "rule.backup_role",
    "rule.backup_session",
    "rule.backup_overdue",
)
_add("النسخة الاحتياطية الليلية فشلت", "افتح صفحة السيرفر وشوف سبب الفشل قبل الليلة الجاية.", "backup.failed")
_add("مفيش نسخة احتياطية حديثة", "اتأكد إن النسخ الليلي شغال.", "backup.stale")
_add("النسخة الاحتياطية خارج السيرفر متأخرة", "راجع رفع النسخ للتخزين الخارجي.", "backup.offsite")
_add("المنصة بطيئة أو فيها أخطاء", _MONITOR, "rule.app_p95", "rule.app_5xx", "rule.app_exceptions", "rule.app_timeouts")
_add("في مهام خلفية بتفشل", _MONITOR, "rule.jobs_failed")
_add("في تحديثات أمان مستنية على السيرفر", "ثبّت التحديثات في وقت مناسب.", "rule.security_updates")
_add("السيرفر محتاج إعادة تشغيل", "أعد تشغيله في وقت مناسب.", "rule.reboot")
_add("في منفذ مفتوح على الإنترنت مش المفروض يكون مفتوح", "اقفل المنفذ من جدار الحماية.", "rule.public_port")
_add(
    "بصمة مفتاح السيرفر (host key) اتغيرت", "ما تكملش أي عملية لحد ما تتأكد إن التغيير منك.", "server.host_key_mismatch"
)
_add("تجهيز السيرفر فشل", "افتح صفحة السيرفر وشوف السبب وأعد المحاولة.", "server.prepare_failed")
_add("مفتاح اللوحة المؤقت (root) لسه على السيرفر", "امسح المفتاح من السيرفر فورًا.", "server.prepare_root_key_left")
_add("تحديث عناوين اللوحة على السيرفر فشل", "أعد المحاولة من صفحة السيرفر.", "server.endpoints_failed")
# deployments and releases
_add("النشر فشل", "افتح صفحة النشر وشوف السبب.", "deploy.failed")
_add(
    "النشر خلص بس السيرفر ما أكدش النسخة خلال 10 دقايق",
    "افتح صفحة التنبيهات وشوف حالة المراقبة.",
    "deploy.verify_failed",
)
_add("نتيجة النشر مش معروفة", "راجع السيرفر بنفسك وسجل النتيجة من صفحة النشر.", "deploy.unknown")
_add("كلمة سر سحب الصور ما اتلغتش بعد النشر", "الغيها من إعدادات السجل (registry).", "deploy.pull_password_not_revoked")
_add(
    "اتأكد نشر على سيرفر Live من غير شخص تاني",
    "لو مش إنت اللي عملت كده، راجع فورًا.",
    "deploy.live_without_second_person",
)
_add(
    "النشر تم لكن الأقسام المدفوعة مقفولة",
    "سلّم ملف المميزات للسيرفر من صفحة العميل.",
    "deployment.first_gated_features_failed",
)
_add("توقيع الإصدار أو نسخه اترفض", "ما تستخدمش الإصدار ده لحد ما تعرف السبب.", "release.mirror_refused")
_add("نسخ الإصدار فشل", "حل السبب وأعد النسخ من صفحة الإصدارات.", "release.mirror_failed")
_add("صور العميل اتبنت من جديد", "أعد نشر الإصدار على سيرفر العميل.", "release.client_rebuilt")
_add("صور العميل مستنية إعادة بناء", "تابع إعادة البناء قبل النشر.", "release.client_rebuild_pending")
_add("تحديث اللوحة ما اكتملش", "افتح صفحة تحديث اللوحة وشوف النتيجة.", "panel.update_failed")
_add(
    "طلب تحديث اللوحة من غير شخص تاني للموافقة",
    "لو مش إنت اللي طلبته، الغيه فورًا.",
    "panel.update_without_second_person",
)
# features files and suspension
_add("ملف المميزات متعلق للمراجعة", "راجع الطلب من صفحة العميل ووافق أو الغيه.", "features.hold")
_add("الموقّع رفض يوقّع ملف المميزات", "افتح صفحة العميل وشوف السبب.", "features.sign_refused")
_add("طلب إيقاف عميل في الانتظار", "راجع الطلب؛ تقدر توافق أو تلغي.", "clients.suspension_pending")
_add("تسليم ملف المميزات للسيرفر فشل", "أعد التسليم من صفحة العميل.", "features.delivery_failed")
_add("ملف المميزات على السيرفر مختلف عن المسجل", "راجع السيرفر وأعد التسليم.", "features.file_mismatch")
_add("السيرفر ما أكدش تجديد ملف المميزات", "راجع السيرفر قبل ما الملف ينتهي.", "features.renewal_not_confirmed")
_add("ملف المميزات انتهى", "وقّع وسلّم ملف جديد فورًا.", "features.expired")
_add("ملف موقّع بالمفتاح القديم قرب ينتهي", "انقل العميل للتوقيع من اللوحة قبل الميعاد.", "features.mac_key_expiring")
# finance
_add("فاتورة متأخرة", "تابع التحصيل مع العميل.", "finance.invoice_overdue")
_add("مقترح إيقاف عميل بسبب التأخر في الدفع", "قرر: إيقاف أو مهلة.", "finance.suspension_proposal")
_add("التقرير الشهري للعميل ما وصلش", "تأكد إن سيرفر العميل بيبعت التقرير.", "finance.report_missing")
_add("وصل تقرير شهري بأرقام متعارضة", "افتح التعارض وحدد الرقم الصحيح.", "finance.report_conflict")
_add(
    "أرقام المبيعات من السيرفر متعارضة",
    "راجع المبيعات في صفحة العميل.",
    "finance.sales_conflict",
    "finance.sales_totals_conflict",
    "finance.sales_mismatch",
)
_add(
    "في أحداث مبيعات ناقصة",
    "تأكد إن سيرفر العميل بيبعت كل الأحداث.",
    "finance.sales_gap",
    "finance.sales_undelivered",
    "finance.sales_totals_pending",
    "finance.sales_checks",
)
_add("مبيعات جت من سيرفر تاني للعميل", "راجع سيرفرات العميل.", "finance.sales_other_server")
_add("اختبار استرجاع النسخة المشفرة متأخر", "اعمل اختبار استرجاع لملف الإعدادات.", "env_backup.drill_overdue")
_add("قناة إرسال التنبيهات بتفشل", "راجع إعدادات البريد أو Telegram.", "notifications.channel_failing")

UNKNOWN_ALERT = ("تنبيه جديد من اللوحة", "افتح صفحة التنبيهات وراجع التفاصيل.")


def alert(kind: str) -> tuple[str, str]:
    return ALERTS.get(kind, UNKNOWN_ALERT)


# Owners' notices stored by the signer and the ssh-worker as English text (their outboxes): the Arabic is chosen by the
# event's action when the default worker sends them. The stored English stays in the panel.
_STORED: dict[str, tuple[str, str]] = {
    "features.hold_started": ("ملف المميزات متعلق قبل التوقيع", "راجع الطلب من صفحة العميل؛ أي مالك يقدر يلغيه."),
    "features.hold_link_changed": ("رابط الدعم اتغير في ملف متعلق", "راجع الطلب؛ أي مالك يقدر يلغيه."),
    "server.prepare_finished": ("تجهيز السيرفر خلص", "افتح صفحة السيرفر وشوف النتيجة."),
    "server.prepare_key_left": ("مفتاح اللوحة المؤقت (root) لسه على السيرفر", "امسح المفتاح من السيرفر فورًا."),
}


def stored(action: str, name: str) -> Ar:
    what, do = _STORED.get(action, ("إجراء على السيرفر محتاج انتباهك", "افتح اللوحة وراجع التفاصيل."))
    subject = f"{what}: {name}" if name else what
    return Ar(subject, f"{subject}\n\n{TODO}: {do}")
